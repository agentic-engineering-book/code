"""Experiment 65: Forgetting and retention, LangGraph store.

See framework_examples/README.
"""
from langgraph.store.memory import InMemoryStore

from agentic.ecaa import Controller, rule, sample_tasks
from framework_examples.governed import LangChainModel, handle

NEW = sample_tasks(2, seed=65, prefix="N",
                   kinds=("over_limit", "email_stock"))
RETENTION = sample_tasks(2, seed=650, prefix="K", kinds=("valid",))
LESSONS = ("lessons", "procurement", "procurement/1")


def retrieve(store, tick, budget=5):
    """Unexpired lessons, most supported first, at most budget of them.

    Expiry is in task ticks, kept in the item, because the experiment's
    clock is logical; the store's own TTL counts wall-clock minutes.
    """
    alive = [i.value for i in store.search(LESSONS, limit=100)
             if i.value["expires"] >= tick]
    alive.sort(key=lambda v: -v["support"])
    return [v["text"] for v in alive[:budget]]


def first_passes(tasks, lessons):
    return sum(handle(Controller(listed), task, LangChainModel(),
                      lessons=lessons, max_revisions=0)["first_pass"]
               for _, task, listed in tasks)


def run():
    store = InMemoryStore()
    for key, support in (("over_approval_limit", 3), ("stock_unknown", 2)):
        store.put(LESSONS, key, {"text": rule(key), "support": support,
                                 "promoted": 11, "expires": 11 + 20})
    lines = ["lessons promoted at t=11 with a time to live of 20 ticks"]
    for name, tick, budget in (("alive (t=12)", 12, 5),
                               ("budget of one (t=12)", 12, 1),
                               ("expired (t=37)", 37, 5)):
        shown = retrieve(store, tick, budget)
        lines.append(f"  {name:<22}lessons {len(shown)}  new kinds first "
                     f"pass {first_passes(NEW, shown)}/{len(NEW)}")
    lines.append(f"retention, every lesson shown: first pass "
                 f"{first_passes(RETENTION, retrieve(store, 12))}"
                 f"/{len(RETENTION)} valid purchases")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
