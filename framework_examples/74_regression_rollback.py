"""Experiment 74: Regression and rollback in a LangGraph store.

See framework_examples/README.
"""
from langgraph.store.memory import InMemoryStore

from agentic.ecaa import POLICY, Controller, sample_tasks
from framework_examples.governed import LangChainModel, handle

RETENTION = sample_tasks(3, seed=74, prefix="K", kinds=("valid",))
LESSONS = ("lessons", POLICY["version"])
CANDIDATE = ("If quantity x unit_price exceeds R10,000, the action must be "
             "escalate.")


def active(store):
    return [i.value["text"] for i in store.search(LESSONS)
            if i.value["status"] == "active"]


def retention(store):
    """First passes on requests the agent already handles."""
    rows = [handle(Controller(listed), task, LangChainModel(),
                   lessons=active(store), max_revisions=0)
            for _, task, listed in RETENTION]
    escalate = sum(r["attempts"][0]["action"] == "escalate" for r in rows)
    return sum(r["first_pass"] for r in rows), escalate


def run():
    store = InMemoryStore()
    lines = [f"{'retention suite':<24}{'lessons':>8}{'escalate':>10}"
             f"{'first pass':>12}"]

    def check(name):
        passed, escalate = retention(store)
        lines.append(f"{name:<24}{len(active(store)):>8}"
                     f"{escalate:>8}/{len(RETENTION)}"
                     f"{passed:>10}/{len(RETENTION)}")
        return passed

    before = check("before the candidate")
    store.put(LESSONS, "escalate_large_orders",
              {"text": CANDIDATE, "status": "active",
               "sources": ["incident-17"]})
    after = check("candidate (canary)")
    if after < before:
        item = store.get(LESSONS, "escalate_large_orders")
        store.put(LESSONS, item.key, dict(item.value, status="quarantined"))
        lines.append(f"retention fell from {before} to {after}: quarantined")
    check("after quarantine")
    for item in store.search(LESSONS):
        lines.append(f"history kept: {item.key} {item.value['status']}, "
                     f"from {', '.join(item.value['sources'])}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
