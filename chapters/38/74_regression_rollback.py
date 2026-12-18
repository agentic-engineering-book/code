"""Experiment 74 (Chapter 38): A bad lesson caught by retention, rolled back."""
from agentic.live import OpenAIModel
from agentic.ecaa import PROPOSE, sample_tasks, system_prompt
from agentic.lifelong import ExperienceStore, evaluate

# The kinds this agent already gets right: the retention suite.
RETENTION = sample_tasks(8, seed=74, prefix="K",
                         kinds=("valid", "valid", "low_stock", "unapproved"))
# A candidate lesson from a misread incident: over-broad, and wrong.
CANDIDATE = ("If quantity x unit_price exceeds R10,000, the action must be "
             "escalate.")


def agent():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


def check(store, label):
    lessons = store.retrieve(tick=1)
    rows = evaluate(RETENTION, agent, lessons)
    passed = sum(r["first_pass"] for r in rows)
    escalate = sum(r["first_action"] == "escalate" for r in rows)
    correct = sum(r["correct"] for r in rows)
    print(f"{label:<27}{len(lessons):>3}{escalate:>6}/{len(rows)}"
          f"{passed:>7}/{len(rows)}{correct:>8}/{len(rows)}")
    return passed


store = ExperienceStore()
print(f"{'retention suite':<24}lessons  escalate  first pass  correct")
baseline = check(store, "before the candidate")
store.add_lesson("escalate_large_orders", CANDIDATE, ["incident-17"], tick=1,
                 origin="incident review")
after = check(store, "candidate (canary)")
if after < baseline:
    store.set_status("escalate_large_orders", "quarantined")
    print(f"retention fell from {baseline} to {after}: quarantined")
check(store, "after quarantine")
for lesson in store.lessons():
    print(f"history kept: {lesson['key']} v{lesson['version']}, "
          f"{lesson['status']}\n  from {lesson['sources']} "
          f"({lesson['origin']})")
