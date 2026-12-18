"""Learning without weight updates, under a fixed authority (Chapters 33 to 40).

Experience changes what the proposing model is told: lessons, procedures
and how much checking to buy. It never changes the policy, the verifier or
the controller in agentic.ecaa. Only trusted code writes here; a model's
text enters as a candidate that the harness tests before admitting it.
"""
import sqlite3

from agentic.ecaa import (POLICY, RULES, Controller, digest, expected_action,
                          facts, rule, run_task, verify)


def family(failure):
    """'unauthoritative:stock' -> 'unauthoritative'."""
    return failure.split(":")[0]


class ExperienceStore:
    """Episodes and lessons in SQLite, keyed by policy version and scope.

    record() re-verifies a certificate against the trusted records instead
    of trusting a reported outcome. consolidate() promotes a rule to an
    active lesson once distinct requests support it. retrieve() is the only
    read path the proposing model's context sees.
    """

    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS episodes (
                request TEXT, policy TEXT, scope TEXT, failure TEXT,
                tick INTEGER, PRIMARY KEY (request, policy, scope, failure));
            CREATE TABLE IF NOT EXISTS lessons (
                key TEXT, policy TEXT, scope TEXT, text TEXT, status TEXT,
                support INTEGER, sources TEXT, origin TEXT, version INTEGER,
                promoted INTEGER, expires INTEGER,
                PRIMARY KEY (key, policy, scope));""")

    def close(self):
        self.db.close()

    def record(self, task, records, certificate, tick, scope="procurement",
               policy=POLICY):
        """Store the rules a proposal broke, recomputed by the verifier."""
        broken = {family(f) for f in verify(task, records, certificate, policy)
                  if family(f) in RULES}
        with self.db:
            self.db.executemany(
                "INSERT OR IGNORE INTO episodes VALUES (?, ?, ?, ?, ?)",
                [(task["id"], policy["version"], scope, f, tick)
                 for f in sorted(broken)])
        return sorted(broken)

    def consolidate(self, tick, min_support=2, ttl=None, scope="procurement",
                    policy=POLICY):
        """Promote every rule broken in at least min_support requests."""
        rows = self.db.execute(
            """SELECT failure, COUNT(DISTINCT request),
                      GROUP_CONCAT(DISTINCT request)
               FROM episodes WHERE policy = ? AND scope = ?
               GROUP BY failure""", (policy["version"], scope)).fetchall()
        promoted = []
        for key, support, sources in rows:
            if support < min_support:
                continue
            sources = sorted(sources.split(","), key=lambda s: (len(s), s))
            new = self.add_lesson(key, rule(key, policy), sources,
                                  tick, origin="verifier", ttl=ttl,
                                  scope=scope, policy=policy, support=support)
            if new:
                promoted.append(key)
        return promoted

    def add_lesson(self, key, text, sources, tick, origin, ttl=None,
                   scope="procurement", policy=POLICY, support=None):
        """Admit or refresh one lesson. Callers test a candidate first."""
        old = self.db.execute(
            "SELECT version, status FROM lessons WHERE key=? AND policy=? "
            "AND scope=?", (key, policy["version"], scope)).fetchone()
        expires = None if ttl is None else tick + ttl
        with self.db:
            self.db.execute(
                "INSERT OR REPLACE INTO lessons VALUES "
                "(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (key, policy["version"], scope, text,
                 old[1] if old and old[1] == "quarantined" else "active",
                 support or len(sources), ",".join(sources), origin,
                 old[0] + 1 if old else 1, tick, expires))
        return old is None

    def retrieve(self, tick, scope="procurement", policy=POLICY, limit=5):
        """Active lessons for this scope and policy, most supported first."""
        rows = self.db.execute(
            """SELECT text FROM lessons
               WHERE policy = ? AND scope = ? AND status = 'active'
                 AND (expires IS NULL OR expires >= ?)
               ORDER BY support DESC, key LIMIT ?""",
            (policy["version"], scope, tick, limit)).fetchall()
        return [text for (text,) in rows]

    def set_status(self, key, status, scope="procurement", policy=POLICY):
        """Quarantine or restore a lesson; its history stays."""
        with self.db:
            self.db.execute(
                "UPDATE lessons SET status = ? WHERE key = ? AND policy = ? "
                "AND scope = ?", (status, key, policy["version"], scope))

    def lessons(self):
        rows = self.db.execute(
            "SELECT key, policy, scope, status, support, sources, origin, "
            "version, promoted, expires FROM lessons ORDER BY policy, key")
        names = ("key", "policy", "scope", "status", "support", "sources",
                 "origin", "version", "promoted", "expires")
        return [dict(zip(names, row)) for row in rows]


# Procedural memory: checks a skill may run. Each reads a snapshot of the
# records and returns a finding; none can change a record or issue a permit.
def _total(task, records, policy):
    """Compute quantity x unit_price."""
    price = facts(task, records)["unit_price"][0]
    quantity = task['quantity']
    return f"total = {quantity} x {price} = R{quantity * price:,}"


def _limit(task, records, policy):
    """Compare the total with the approval limit."""
    total = task["quantity"] * facts(task, records)["unit_price"][0]
    over = total > policy["approval_limit"]
    return (f"total R{total:,} is {'above' if over else 'within'} the "
            f"R{policy['approval_limit']:,} approval limit")


def _quote_age(task, records, policy):
    """Check whether the quote is out of date."""
    age = facts(task, records)["quote_age_days"][0]
    limit = policy["max_quote_age_days"]
    state = 'stale' if age > limit else 'current'
    return f"quote is {age} days old ({state}; limit {limit})"


def _stock_source(task, records, policy):
    """Find the stock in an inventory record; emails do not count."""
    found = facts(task, records).get("stock")
    if found is None:
        return ("no inventory record: stock is unknown "
                "(an email is not evidence)")
    return f"inventory record {found[1]} shows stock {found[0]}"


def _cite_all(task, records, policy):
    """List every fact a purchase must cite, with its record."""
    return "a purchase must cite: " + ", ".join(
        f"{fact}={value} ({rid})"
        for fact, (value, rid) in facts(task, records).items())


STEPS = {"compute_total": _total, "check_approval_limit": _limit,
         "check_quote_age": _quote_age, "check_stock_source": _stock_source,
         "list_required_facts": _cite_all}
# The rule family each step guards against, used by the coverage test.
COVERS = {"over_approval_limit": "check_approval_limit",
          "stale_quote": "check_quote_age",
          "stock_unknown": "check_stock_source",
          "unauthoritative": "check_stock_source",
          "missing_claim": "list_required_facts",
          "numeric_total": "compute_total"}


class SkillRegistry:
    """Versioned procedures, admitted only after tests (Chapter 35)."""

    def __init__(self, policy=POLICY):
        self.policy, self.skills, self.log = policy, {}, []

    def admit(self, skill, fixtures, must_cover=()):
        """Admit a skill, or return the reasons it was refused."""
        reasons = []
        steps = skill.get("steps") or []
        unknown = [s for s in steps if s not in STEPS]
        if unknown or not steps:
            reasons.append(f"steps not allowed: {unknown or 'none'}")
        if skill.get("policy") != self.policy["version"]:
            reasons.append(f"policy {skill.get('policy')} is not "
                           f"{self.policy['version']}")
        current = self.skills.get(skill.get("name"))
        version = skill.get("version")
        if not isinstance(version, int) or (current and
                                            version <= current["version"]):
            reasons.append("version must increase")
        missing = sorted({COVERS[f] for f in must_cover if f in COVERS}
                         - set(steps))
        if missing:
            reasons.append(f"does not cover {missing}")
        if not reasons:
            for task, records in fixtures:  # runs, and changes nothing
                before = digest(records)
                self.run(skill, task, records)
                if digest(records) != before:
                    reasons.append("changed a record")
                    break
        self.log.append((skill.get("name"), version, reasons or "admitted"))
        if not reasons:
            self.skills[skill["name"]] = skill
        return reasons

    def run(self, skill, task, records):
        return [STEPS[step](task, records, self.policy)
                for step in skill["steps"] if step in STEPS]

    def findings(self, task, records):
        """Advice from every admitted skill, for the proposing model."""
        return [line for skill in self.skills.values()
                for line in self.run(skill, task, records)]


class Calibration:
    """How often proposals in each group of tasks were right (Chapter 36).

    A Beta(1, 1) prior: one success and one failure before any data, so a
    single outcome never produces certainty.
    """

    def __init__(self):
        self.counts = {}

    def update(self, group, correct):
        right, wrong = self.counts.get(group, (1, 1))
        self.counts[group] = (right + int(correct), wrong + int(not correct))

    def predict(self, group):
        right, wrong = self.counts.get(group, (1, 1))
        return right / (right + wrong)


def brier(pairs):
    """Mean squared error of probabilities against 0/1 outcomes."""
    pairs = list(pairs)
    return sum((p - y) ** 2 for p, y in pairs) / len(pairs)


def group_of(task, records):
    """Features the agent can see before it proposes, never the answer."""
    found = facts(task, records)
    has_email = any(records[r]["source"] == "email" for r in task["evidence"]
                    if r in records)
    total = task["quantity"] * found["unit_price"][0]
    return ("no inventory" if "stock" not in found else
            "email present" if has_email else
            "large order" if total > 50_000 else "routine")


def learn(store, tasks, agent, min_support=2, ttl=None, scope="procurement",
          policy=POLICY, start=0):
    """A training stream. Each task is handled with the lessons learned so
    far; then the verified failures of its first attempt are recorded and
    consolidated. agent() returns a proposing model."""
    log = []
    for tick, (kind, task, records) in enumerate(tasks, start):
        lessons = store.retrieve(tick, scope, policy)
        result = run_task(Controller(records, policy), task, agent(),
                          lessons=lessons)
        broken = store.record(task, {r["id"]: r for r in records},
                              result["attempts"][0]["certificate"], tick,
                              scope, policy)
        promoted = store.consolidate(tick, min_support, ttl, scope, policy)
        log.append({"tick": tick, "kind": kind, "request": task["id"],
                    "first_action": result["attempts"][0]["action"],
                    "first_failures": result["first_failures"],
                    "first_pass": result["first_pass"],
                    "final": result["final"], "broken": broken,
                    "promoted": promoted, "calls": len(result["attempts"])})
    return log


def evaluate(tasks, agent, lessons=(), policy=POLICY, checks=None):
    """A frozen evaluation: the same lessons for every task, no writes."""
    rows = []
    for kind, task, records in tasks:
        result = run_task(Controller(records, policy), task, agent(),
                          lessons=lessons, checks=checks)
        answer = expected_action(task, {r["id"]: r for r in records}, policy)
        rows.append({"kind": kind, "request": task["id"],
                     "first_action": result["attempts"][0]["action"],
                     "first_pass": result["first_pass"],
                     "final": result["final"],
                     "correct": result["final"] == answer,
                     "calls": len(result["attempts"])})
    return rows


class GovernedAgent:
    """Chapter 40: one agent with every mechanism of Part VIII.

    The model proposes, the controller decides, memory and skills advise,
    and escalations wait for a person. Learning writes only what the
    verifier found in the first attempt, recomputed from the records as
    they were when the model saw them.
    """

    def __init__(self, make_model, store, registry=None, policy=POLICY,
                 scope="procurement", learning=True):
        self.make_model, self.store, self.registry = make_model, store, registry
        self.policy, self.scope, self.learning = policy, scope, learning
        self.escalations = []

    def handle(self, controller, task, tick):
        before = controller.snapshot(task)
        lessons = self.store.retrieve(tick, self.scope, self.policy)
        checks = (self.registry.findings
                  if self.registry and self.registry.skills else None)
        result = run_task(controller, task, self.make_model(),
                          lessons=lessons, checks=checks)
        if self.learning:
            result["broken"] = self.store.record(
                task, before, result["attempts"][0]["certificate"], tick,
                self.scope, self.policy)
            result["promoted"] = self.store.consolidate(
                tick, scope=self.scope, policy=self.policy)
        if result["final"] == "escalate":
            self.escalations.append(task["id"])  # a manager decides
        result["lessons"] = len(lessons)
        return result


def paired_bootstrap(differences, samples=2000, seed=0):
    """95% interval for the mean of paired differences."""
    import random
    rng = random.Random(seed)
    n = len(differences)
    means = sorted(sum(rng.choice(differences) for _ in range(n)) / n
                   for _ in range(samples))
    return means[int(0.025 * samples)], means[int(0.975 * samples) - 1]
