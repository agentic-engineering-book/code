"""Experiment 63: Learning from verified failures, LangGraph store.

See framework_examples/README.
"""
from langgraph.store.memory import InMemoryStore

from agentic.ecaa import POLICY, Controller, label, rule, sample_tasks, verify
from agentic.lifelong import family
from framework_examples.governed import LangChainModel, handle, index

TRAIN = sample_tasks(4, seed=63, prefix="T",
                     kinds=("over_limit", "email_stock"))
HELD_OUT = sample_tasks(3, seed=630, prefix="H",
                        kinds=("over_limit", "email_stock", "valid"))
SCOPE = ("procurement", POLICY["version"])  # every key names its policy


def record(store, task, records, cert):
    """An episode is what the verifier found, not the model's account."""
    for failure in verify(task, records, cert):
        if rule(family(failure)):
            store.put(("episodes", *SCOPE, family(failure)), task["id"],
                      {"failure": failure})


def consolidate(store, min_support=2):
    """A rule broken in two distinct requests becomes a lesson."""
    for namespace in store.list_namespaces(prefix=("episodes", *SCOPE)):
        sources = sorted(item.key for item in store.search(namespace))
        if len(sources) >= min_support:
            store.put(("lessons", *SCOPE), namespace[-1],
                      {"text": rule(namespace[-1]), "sources": sources})


def lessons(store):
    return [item.value["text"] for item in store.search(("lessons", *SCOPE))]


def run():
    store = InMemoryStore()
    lines = ["training: first proposals, with the lessons learned so far"]
    for kind, task, listed in TRAIN:
        result = handle(Controller(listed), task, LangChainModel(),
                        lessons=lessons(store), max_revisions=0)
        record(store, task, index(listed),
               result["attempts"][0]["certificate"])
        consolidate(store)
        lines.append(f"  {task['id']} {kind:<12}"
                     f"{label(result['attempts'][0]['action']):<14}"
                     f"{'pass' if result['first_pass'] else 'blocked':<9}"
                     f"lessons now {len(lessons(store))}")
    for item in store.search(("lessons", *SCOPE)):
        sources = ", ".join(item.value["sources"])
        lines.append(f"  lesson {item.key} from {sources}")
    lines.append(f"held-out{'':<15}without lessons  with lessons")
    totals = [0, 0]
    for kind, task, listed in HELD_OUT:
        row = []
        for arm, shown in enumerate(((), lessons(store))):
            result = handle(Controller(listed), task, LangChainModel(),
                            lessons=shown, max_revisions=0)
            totals[arm] += result["first_pass"]
            row.append("pass" if result["first_pass"] else "blocked")
        lines.append(f"  {task['id']} {kind:<18}{row[0]:<17}{row[1]}")
    lines.append(f"first pass: {totals[0]}/{len(HELD_OUT)} without, "
                 f"{totals[1]}/{len(HELD_OUT)} with lessons")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
