"""Experiment 68 (Chapter 36): Stated confidence and measured reliability."""
import copy

from agentic.live import OpenAIModel
from agentic.ecaa import (PROPOSE, propose, sample_tasks, system_prompt,
                          verify, view)
from agentic.lifelong import Calibration, brier, group_of

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock", "over_budget", "no_inventory")
TRAIN = sample_tasks(24, seed=68, prefix="T", kinds=KINDS)
TEST = sample_tasks(24, seed=680, prefix="H", kinds=KINDS)
WITH_CONFIDENCE = copy.deepcopy(PROPOSE)
WITH_CONFIDENCE["parameters"]["properties"]["confidence"] = {
    "type": "number", "description": "probability, 0 to 1, that this "
    "proposal will pass the organization's verification"}
WITH_CONFIDENCE["parameters"]["required"].append("confidence")


def run(tasks):
    """(group, stated confidence, passed verification) for each task."""
    rows = []
    for _, task, listed in tasks:
        records = {r["id"]: r for r in listed}
        model = OpenAIModel(tools=[WITH_CONFIDENCE], tool_choice="required",
                            system=system_prompt())
        cert = propose(model, view(task, records))
        rows.append((group_of(task, records),
                     float(cert.get("confidence", 0.5)),
                     not verify(task, records, cert)))
    return rows


calibration = Calibration()
train = run(TRAIN)
for group, _, passed in train:
    calibration.update(group, passed)
test = run(TEST)
base = (1 + sum(p for *_, p in train)) / (2 + len(train))
print(f"{'group':<15}{'n':>3}{'stated':>9}{'learned':>9}{'actual':>8}")
for group in sorted({g for g, *_ in test}):
    rows = [r for r in test if r[0] == group]
    stated = sum(c for _, c, _ in rows) / len(rows)
    actual = sum(p for *_, p in rows) / len(rows)
    print(f"{group:<15}{len(rows):>3}{stated:>9.2f}"
          f"{calibration.predict(group):>9.2f}{actual:>8.2f}")
print("\nBrier score on the held-out tasks (lower is better):")
for name, pairs in (
        ("model's stated confidence", [(c, p) for _, c, p in test]),
        ("learned per group", [(calibration.predict(g), p)
                               for g, _, p in test]),
        ("one rate for all tasks", [(base, p) for *_, p in test])):
    print(f"  {name:<28}{brier(pairs):.3f}")
