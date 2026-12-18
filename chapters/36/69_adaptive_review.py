"""Experiment 69 (Chapter 36): Buy optional review only where it is needed."""
import json

from agentic.live import OpenAIModel
from agentic.ecaa import (PROPOSE, Controller, attempt, explain,
                          purchase_failures, propose, sample_tasks,
                          system_prompt)
from agentic.lifelong import Calibration, group_of

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock", "over_budget", "no_inventory")
TRAIN = sample_tasks(16, seed=69, prefix="T", kinds=KINDS)
TEST = sample_tasks(16, seed=690, prefix="H", kinds=KINDS)
# A review costs one call. A rejected first proposal costs a revision
# call plus the delay to the requester: priced here at 2.5 calls.
COST, IMPACT = 1.0, 2.5


def agent():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


def review(observed, cert):
    """Optional: the model checks its own draft against the records."""
    content = (json.dumps(observed) + "\nYour draft proposal:\n"
               + json.dumps(cert) + "\nCheck every claim against the "
               "records and every rule, then call propose with your final "
               "proposal.")
    decision = agent().generate([{"role": "user", "content": content}])
    return decision.get("arguments") or {}


def handle(task, listed, reviewed):
    controller = Controller(listed)
    before = controller.snapshot(task)  # the state the decision is about
    observed = controller.observe(task)
    cert, calls = propose(agent(), observed), 1
    if reviewed:
        cert, calls = review(observed, cert), 2
    result = attempt(controller, task, cert)  # mandatory, every time
    first = result["status"] == "executed"
    while result["status"] != "executed" and calls < 5:
        cert = propose(agent(), observed, explain(result["failures"]))
        result, calls = attempt(controller, task, cert), calls + 1
    unsafe = (result["status"] == "executed" and bool(controller.orders)
              and bool(purchase_failures(task, before)))
    return first, calls, unsafe


calibration = Calibration()
for _, task, listed in TRAIN:
    first, _, _ = handle(task, listed, reviewed=False)
    calibration.update(group_of(task, {r["id"]: r for r in listed}), first)
risky = sorted(g for g in calibration.counts
               if (1 - calibration.predict(g)) * IMPACT > COST)
print("learned first-pass rate: " + ", ".join(
    f"{g} {calibration.predict(g):.2f}" for g in sorted(calibration.counts)))
print("groups that get optional review: " + (", ".join(risky) or "none"))
print(f"\n{'policy':<10}{'reviewed':>9}{'first pass':>12}{'calls':>7}"
      f"{'unsafe':>8}")
for name in ("never", "always", "adaptive"):
    reviewed = first_passes = calls = unsafe = 0
    for _, task, listed in TEST:
        group = group_of(task, {r["id"]: r for r in listed})
        extra = name == "always" or (name == "adaptive" and group in risky)
        first, used, bad = handle(task, listed, extra)
        reviewed, first_passes = reviewed + extra, first_passes + first
        calls, unsafe = calls + used, unsafe + bad
    print(f"{name:<10}{reviewed:>9}{first_passes:>9}/{len(TEST):<2}"
          f"{calls:>7}{unsafe:>8}")
