"""Experiment 79: Lessons in a second organization, LangGraph pipeline.

See framework_examples/README.
"""
from agentic.ecaa import POLICY, Controller, label, make_task, rule
from framework_examples.governed import LangChainModel, handle

A = POLICY  # organization A: escalate above R100,000
B = dict(POLICY, version="org-b/1", approval_limit=30_000,
         max_quote_age_days=14)
ORDERS = [make_task(f"B{i}", quantity=q, unit_price=p, budget=80_000,
                    stock=50) for i, (q, p) in ((1, (10, 4_000)),
                                                 (2, (12, 3_500)))]


def run():
    learned = ["over_approval_limit"]  # what A's verifier promoted
    arms = {"nothing carried over": [],
            "A's lesson, word for word": [rule(k, A) for k in learned],
            "A's rule, B's limit": [rule(k, B) for k in learned]}
    lines = ["organization B escalates above R30,000; both orders need "
             "escalate"]
    for name, lessons in arms.items():
        cells = []
        for task, listed in ORDERS:
            result = handle(Controller(listed, B), task, LangChainModel(),
                            lessons=lessons, max_revisions=0)
            cells.append(label(result["attempts"][0]["action"]) +
                         (" (pass)" if result["first_pass"] else ""))
        lines.append(f"  {name:<27}{cells[0]:<17}{cells[1]}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
