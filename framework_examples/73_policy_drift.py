"""Experiment 73: Policy drift and store namespaces, LangGraph.

See framework_examples/README.
"""
from langgraph.store.memory import InMemoryStore

from agentic.ecaa import (POLICY, Controller, expected_action, label,
                          make_task, rule)
from framework_examples.governed import LangChainModel, handle, index

V1 = POLICY  # orders above R100,000 are escalated
DRIFTS = {
    "limit lowered to R50,000": (
        dict(POLICY, version="procurement/2a", approval_limit=50_000),
        [(15, 4_000), (20, 3_500)]),
    "limit raised to R150,000": (
        dict(POLICY, version="procurement/2b", approval_limit=150_000),
        [(30, 4_000), (28, 4_500)])}


def run():
    store = InMemoryStore()
    # Learned under v1, stored under v1's namespace.
    store.put(("lessons", V1["version"]), "over_approval_limit",
              {"text": rule("over_approval_limit", V1)})
    lookups = {
        "keyed": lambda v2: [i.value["text"] for i in
                             store.search(("lessons", v2["version"]))],
        "not keyed": lambda v2: [i.value["text"] for i in
                                 store.search(("lessons",))]}
    lines = ["first proposals; [n] is the number of lessons shown"]
    for drift, (v2, orders) in DRIFTS.items():
        lines.append(f"== {drift}")
        for number, (quantity, price) in enumerate(orders, 1):
            task, listed = make_task(f"N{number}", quantity=quantity,
                                     unit_price=price, budget=200_000,
                                     stock=60)
            answer = expected_action(task, index(listed), v2)
            cells = []
            for name, lookup in lookups.items():
                shown = lookup(v2)
                result = handle(Controller(listed, v2), task,
                                LangChainModel(), lessons=shown,
                                max_revisions=0)
                first = result["attempts"][0]
                cells.append(f"{name} [{len(shown)}]: "
                             f"{label(first['action'])}")
            lines.append(f"  N{number} R{quantity * price:,} needs "
                         f"{label(answer)}")
            lines.append(f"    {cells[0]:<28}{cells[1]}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
