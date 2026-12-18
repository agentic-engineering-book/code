"""Calibration of first-pass verification success per observable task group.

The estimate is the mean of a Beta(1, 1) posterior: one success and one
failure before any data, so a single outcome never produces certainty. A task
group is computed from the evidence the agent gathered before its first
proposal (never from the oracle answer or the hidden state).

The estimate is used for one purpose only: deciding whether to buy the
OPTIONAL, expensive check (counterfactual replay). Mandatory checks always
run, and so does the commit controller.
"""

from __future__ import annotations

import threading
from typing import Any

from ecaa.runtime.ledger import EvidenceLedger
from ecaa.verification.values import values_equal

MANDATORY = ("provenance", "numeric", "policy", "contradiction", "completeness")
OPTIONAL = ("counterfactual",)


def task_group(ledger: EvidenceLedger) -> str:
    """Observable features of a task: a missing official record, correspondence
    that contradicts an official record, or neither ("routine")."""
    observed = ledger.observed_facts()
    features = []
    if any(value is None for value in observed.values()):
        features.append("missing record")
    for evidence in ledger:
        for key, value in evidence.content.items():
            fact = key.removeprefix("claimed.")
            if fact != key and fact in observed and not values_equal(value, observed[fact]):
                features.append("conflicting correspondence")
                break
        if "conflicting correspondence" in features:
            break
    return " + ".join(features) or "routine"


class Calibration:
    def __init__(self, threshold: float = 0.85, min_observations: int = 5):
        self.threshold, self.min_observations = threshold, min_observations
        self.counts: dict[str, list[int]] = {}   # group -> [successes, failures]
        self.frozen = False
        self._lock = threading.Lock()

    def freeze(self) -> None:
        self.frozen = True

    def unfreeze(self) -> None:
        self.frozen = False

    def update(self, group: str, success: bool) -> bool:
        """Count one first-pass outcome; ignored (returns False) while frozen."""
        if self.frozen:
            return False
        with self._lock:
            counts = self.counts.setdefault(group, [0, 0])
            counts[0 if success else 1] += 1
        return True

    def observations(self, group: str) -> int:
        return sum(self.counts.get(group, [0, 0]))

    def predict(self, group: str) -> float:
        successes, failures = self.counts.get(group, [0, 0])
        return (successes + 1) / (successes + failures + 2)

    def schedule(self, group: str) -> dict[str, Any]:
        """Whether to run the optional checks for a task in ``group``."""
        p, n = self.predict(group), self.observations(group)
        confident = n >= self.min_observations and p >= self.threshold
        reason = (f"P(first pass) = {p:.2f} from {n} past tasks"
                  + (f" >= {self.threshold:.2f}: skip the optional checks" if confident
                     else f"; below {self.threshold:.2f} or fewer than {self.min_observations} "
                          "tasks: run them"))
        return {"group": group, "p_first_pass": round(p, 4), "observations": n,
                "run_optional": not confident, "reason": reason,
                "mandatory": list(MANDATORY), "optional": list(OPTIONAL)}

    def table(self) -> list[dict[str, Any]]:
        return [{"group": g, "successes": s, "failures": f,
                 "p_first_pass": round(self.predict(g), 4)}
                for g, (s, f) in sorted(self.counts.items())]

    def reset(self) -> None:
        with self._lock:
            self.counts.clear()


def brier(pairs) -> float:
    """Mean squared error of predicted probabilities against 0/1 outcomes."""
    pairs = list(pairs)
    return sum((p - float(y)) ** 2 for p, y in pairs) / len(pairs) if pairs else float("nan")
