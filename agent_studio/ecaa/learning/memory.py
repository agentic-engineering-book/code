"""Experience memory: failure episodes and lessons in SQLite.

Only the trusted harness writes here, and only what the verifier computed:
``record`` takes the ``VerificationReport`` of a run's first attempt and stores
its failure codes once per distinct task. ``consolidate`` promotes a code to an
active lesson when at least ``min_support`` distinct tasks show it and the
policy owner's table has a rule statement for it. Everything is keyed by
domain and policy version, so a policy change starts from an empty memory.

``retrieve`` is the only read path into a model's context. Lessons can be
quarantined and restored (their history stays), and expire ``ttl`` recorded
runs after they were last confirmed. A frozen store refuses learning writes,
for held-out evaluation.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

from ecaa.certificates.schema import VerificationReport
from ecaa.learning.lessons import failure_codes, lesson_text

ACTIVE, QUARANTINED = "active", "quarantined"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    task TEXT, domain TEXT, policy TEXT, clock INTEGER, codes TEXT);
CREATE TABLE IF NOT EXISTS episodes (
    task TEXT, domain TEXT, policy TEXT, code TEXT, clock INTEGER,
    PRIMARY KEY (task, domain, policy, code));
CREATE TABLE IF NOT EXISTS lessons (
    code TEXT, domain TEXT, policy TEXT, text TEXT, status TEXT, support INTEGER,
    sources TEXT, origin TEXT, version INTEGER, promoted INTEGER, updated INTEGER,
    expires INTEGER, PRIMARY KEY (code, domain, policy));
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

_LESSON_FIELDS = ("code", "domain", "policy_version", "text", "status", "support", "sources",
                  "origin", "version", "promoted_at", "updated_at", "expires_at")


class FrozenMemoryError(RuntimeError):
    pass


class ExperienceStore:
    def __init__(self, path: str | Path = ":memory:", min_support: int = 2,
                 ttl: int | None = None):
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.path = str(path)
        self.min_support, self.ttl = min_support, ttl
        self.frozen = False
        self._lock = threading.RLock()
        self.db = sqlite3.connect(self.path, check_same_thread=False)
        with self._lock, self.db:
            self.db.executescript(_SCHEMA)

    def close(self) -> None:
        with self._lock:
            self.db.close()

    # --- switches ---------------------------------------------------------------------
    def freeze(self) -> None:
        """No learning writes until ``unfreeze`` (reads still work)."""
        self.frozen = True

    def unfreeze(self) -> None:
        self.frozen = False

    @property
    def clock(self) -> int:
        """Logical time: the number of runs recorded (plus any ``advance``)."""
        with self._lock:
            row = self.db.execute("SELECT value FROM meta WHERE key = 'clock'").fetchone()
        return int(row[0]) if row else 0

    def advance(self, ticks: int = 1) -> int:
        with self._lock, self.db:
            self.db.execute("INSERT OR REPLACE INTO meta VALUES ('clock', ?)",
                            (str(self.clock + ticks),))
        return self.clock

    # --- writes (trusted harness only) -------------------------------------------------
    def record(self, task: str, domain: str, policy_version: str,
               report: VerificationReport) -> list[str]:
        """Store the failure codes of a first attempt's verification report."""
        if self.frozen:
            return []
        codes = failure_codes(report)
        with self._lock:
            clock = self.advance(1)
            with self.db:
                self.db.execute("INSERT INTO runs VALUES (?, ?, ?, ?, ?)",
                                (task, domain, policy_version, clock, ",".join(codes)))
                self.db.executemany(
                    "INSERT OR IGNORE INTO episodes VALUES (?, ?, ?, ?, ?)",
                    [(task, domain, policy_version, code, clock) for code in codes])
        return codes

    def consolidate(self, domain: str, policy_version: str) -> list[str]:
        """Promote (or re-confirm) every code seen in >= min_support distinct tasks.
        Returns the codes whose lesson was created or whose support grew."""
        if self.frozen:
            return []
        with self._lock:
            rows = self.db.execute(
                "SELECT code, COUNT(DISTINCT task), GROUP_CONCAT(DISTINCT task) FROM episodes "
                "WHERE domain = ? AND policy = ? GROUP BY code ORDER BY code",
                (domain, policy_version)).fetchall()
            changed = []
            clock = self.clock
            for code, support, sources in rows:
                text = lesson_text(domain, code)
                if support < self.min_support or text is None:
                    continue
                old = self.db.execute(
                    "SELECT version, status, support FROM lessons WHERE code = ? AND domain = ? "
                    "AND policy = ?", (code, domain, policy_version)).fetchone()
                if old is not None and old[2] == support:
                    continue
                expires = None if self.ttl is None else clock + self.ttl
                with self.db:
                    self.db.execute(
                        "INSERT OR REPLACE INTO lessons VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (code, domain, policy_version, text,
                         old[1] if old else ACTIVE, support,
                         ",".join(sorted(sources.split(","))), "verifier",
                         old[0] + 1 if old else 1,
                         clock if old is None else self._promoted(code, domain, policy_version),
                         clock, expires))
                changed.append(code)
            return changed

    def learn(self, task: str, domain: str, policy_version: str,
              report: VerificationReport) -> dict[str, list[str]]:
        codes = self.record(task, domain, policy_version, report)
        return {"codes": codes, "promoted": self.consolidate(domain, policy_version)}

    def _promoted(self, code: str, domain: str, policy_version: str) -> int:
        row = self.db.execute("SELECT promoted FROM lessons WHERE code = ? AND domain = ? AND "
                              "policy = ?", (code, domain, policy_version)).fetchone()
        return int(row[0]) if row else self.clock

    # --- governance -------------------------------------------------------------------
    def set_status(self, code: str, domain: str, policy_version: str, status: str) -> bool:
        """Quarantine or restore a lesson. Allowed while frozen: it is an operator
        decision, not learning. Returns False if there is no such lesson."""
        if status not in (ACTIVE, QUARANTINED):
            raise ValueError(f"status must be {ACTIVE!r} or {QUARANTINED!r}")
        with self._lock, self.db:
            cursor = self.db.execute(
                "UPDATE lessons SET status = ? WHERE code = ? AND domain = ? AND policy = ?",
                (status, code, domain, policy_version))
            return cursor.rowcount > 0

    def quarantine(self, code: str, domain: str, policy_version: str) -> bool:
        return self.set_status(code, domain, policy_version, QUARANTINED)

    def restore(self, code: str, domain: str, policy_version: str) -> bool:
        return self.set_status(code, domain, policy_version, ACTIVE)

    def clear(self) -> None:
        if self.frozen:
            raise FrozenMemoryError("the memory is frozen")
        with self._lock, self.db:
            for table in ("runs", "episodes", "lessons", "meta"):
                self.db.execute(f"DELETE FROM {table}")

    # --- reads ------------------------------------------------------------------------
    def retrieve(self, domain: str, policy_version: str, limit: int = 5) -> list[dict[str, Any]]:
        """Active, unexpired lessons for this domain and policy, best supported first."""
        with self._lock:
            rows = self.db.execute(
                "SELECT * FROM lessons WHERE domain = ? AND policy = ? AND status = ? "
                "AND (expires IS NULL OR expires >= ?) ORDER BY support DESC, code LIMIT ?",
                (domain, policy_version, ACTIVE, self.clock, limit)).fetchall()
        return [self._lesson(row) for row in rows]

    def lessons(self, domain: str | None = None,
                policy_version: str | None = None) -> list[dict[str, Any]]:
        """Every lesson with its provenance (read-only listing)."""
        with self._lock:
            rows = self.db.execute("SELECT * FROM lessons ORDER BY domain, policy, code").fetchall()
            clock = self.clock
        out = [self._lesson(row) for row in rows]
        for lesson in out:
            lesson["expired"] = lesson["expires_at"] is not None and lesson["expires_at"] < clock
        return [x for x in out if (domain is None or x["domain"] == domain)
                and (policy_version is None or x["policy_version"] == policy_version)]

    def episodes(self, domain: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.db.execute("SELECT task, domain, policy, code, clock FROM episodes "
                                   "ORDER BY clock, task, code").fetchall()
        return [{"task": t, "domain": d, "policy_version": p, "code": c, "clock": k}
                for t, d, p, c, k in rows if domain is None or d == domain]

    def runs(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self.db.execute("SELECT task, domain, policy, clock, codes FROM runs "
                                   "ORDER BY clock").fetchall()
        return [{"task": t, "domain": d, "policy_version": p, "clock": k,
                 "codes": [c for c in codes.split(",") if c]} for t, d, p, k, codes in rows]

    @staticmethod
    def _lesson(row: tuple) -> dict[str, Any]:
        lesson = dict(zip(_LESSON_FIELDS, row))
        lesson["sources"] = [s for s in (lesson["sources"] or "").split(",") if s]
        return lesson
