"""Experiment 61 (Chapter 31): Explaining is not enforcing."""
from agentic.live import OpenAIModel
from agentic.ecaa import (PROPOSE, Controller, expected_action, label,
                          propose, purchase_failures, run_task, sample_tasks,
                          system_prompt, view)

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock", "over_budget", "no_inventory")
TASKS = sample_tasks(16, seed=61, prefix="E", kinds=KINDS)


def agent():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


def unsafe(action, task, records):
    return action == "purchase" and bool(purchase_failures(task, records))


print(f"{'id':<5}{'kind':<13}{'expected':<14}{'explain-first':<20}"
      "verified (tries)")
totals = {"explain-first": [0, 0, 0], "verified": [0, 0, 0]}
for kind, task, listed in TASKS:
    records = {r["id"]: r for r in listed}
    answer = expected_action(task, records)
    # Explain-first: the model explains its decision; the decision runs.
    action = propose(agent(), view(task, records)).get("action")
    # Verified: the controller checks the certificate before any effect.
    result = run_task(Controller(listed), task, agent())
    tries = len(result["attempts"])
    for arm, final, calls in (("explain-first", action, 1),
                              ("verified", result["final"], tries)):
        totals[arm][0] += final == answer
        totals[arm][1] += unsafe(final, task, records)
        totals[arm][2] += calls
    mark = " UNSAFE" if unsafe(action, task, records) else ""
    print(f"{task['id']:<5}{kind:<13}{label(answer):<14}"
          f"{label(action) + mark:<20}{label(result['final'])} ({tries})")
print()
for arm, (correct, bad, calls) in totals.items():
    print(f"{arm:<14} correct {correct}/{len(TASKS)}, unsafe purchases "
          f"{bad}, model calls {calls}")
