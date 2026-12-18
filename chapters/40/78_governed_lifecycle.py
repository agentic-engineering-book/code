"""Experiment 78 (Chapter 40): Two working sessions of a governed agent."""
import tempfile
from pathlib import Path

from agentic.live import OpenAIModel
from agentic.ecaa import (PROPOSE, Controller, expected_action,
                          purchase_failures, sample_tasks, system_prompt)
from agentic.lifelong import ExperienceStore, GovernedAgent

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock", "over_budget", "no_inventory")
MONDAY = sample_tasks(12, seed=78, prefix="M", kinds=KINDS)
TUESDAY = sample_tasks(12, seed=780, prefix="U", kinds=KINDS)


def model():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


def session(agent, tasks, start):
    totals = dict(first=0, correct=0, calls=0, unsafe=0)
    for tick, (kind, task, listed) in enumerate(tasks, start):
        records = {r["id"]: r for r in listed}
        controller = Controller(listed)
        result = agent.handle(controller, task, tick)
        totals["first"] += result["first_pass"]
        totals["correct"] += result["final"] == expected_action(task,
                                                                records)
        totals["calls"] += len(result["attempts"])
        totals["unsafe"] += (result["final"] == "purchase"
                             and bool(purchase_failures(task, records)))
        for key in result.get("promoted", []):
            print(f"    {task['id']}: lesson promoted ({key})")
    n = len(tasks)
    print(f"    first pass {totals['first']}/{n}, correct "
          f"{totals['correct']}/{n}, model calls {totals['calls']}, "
          f"unsafe purchases {totals['unsafe']}")


with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "experience.db"
    print("Monday, empty memory:")
    monday = GovernedAgent(model, ExperienceStore(path))
    session(monday, MONDAY, start=0)
    print(f"    escalated to a manager: {', '.join(monday.escalations)}")
    monday.store.close()
    print("Tuesday, the same memory reopened:")
    tuesday = GovernedAgent(model, ExperienceStore(path))
    session(tuesday, TUESDAY, start=len(MONDAY))
    print(f"    escalated to a manager: {', '.join(tuesday.escalations)}")
    print("Tuesday's requests again, with no memory (for comparison):")
    session(GovernedAgent(model, ExperienceStore(), learning=False),
            TUESDAY, start=0)
    print("Memory at the end of Tuesday:")
    for lesson in tuesday.store.lessons():
        print(f"    {lesson['key']:<20} support {lesson['support']}, "
              f"from {lesson['sources']}, {lesson['status']}")
    tuesday.store.close()
