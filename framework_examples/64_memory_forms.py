"""Experiment 64: Forms of memory in a LangGraph store.

See framework_examples/README.
"""
from langgraph.store.memory import InMemoryStore

from agentic.ecaa import (Controller, certificate, explain, rule,
                          sample_tasks, verify)
from agentic.lifelong import family
from framework_examples.governed import LangChainModel, handle, index

TRAIN = sample_tasks(4, seed=64, prefix="T",
                     kinds=("over_limit", "email_stock"))
HELD_OUT = sample_tasks(3, seed=640, prefix="H",
                        kinds=("over_limit", "email_stock", "valid"))
SHORT = {"over_limit": "over limit", "email_stock": "email", "valid": "valid"}


def naive_purchase(task, records):
    """The certificate an unchecked proposer writes: buy, citing any
    record, the email included."""
    cert = certificate(task, records)
    for rid in task["evidence"]:
        if records[rid]["source"] == "email":
            cert["claims"].append({"fact": "stock", "evidence": rid,
                                   "value": records[rid]["stock"]})
    return cert


def remember(store):
    """Two forms of the same experience, in two namespaces."""
    support = {}
    for _, task, listed in TRAIN:
        failures = verify(task, index(listed),
                          naive_purchase(task, index(listed)))
        store.put(("memory", "episodes"), task["id"], {"text": (
            f"{task['id']}: proposed purchase; rejected: "
            + "; ".join(explain(failures)))})
        for key in {family(f) for f in failures if rule(family(f))}:
            support.setdefault(key, []).append(task["id"])
    for key, sources in support.items():
        if len(sources) >= 2:
            store.put(("memory", "rules"), key, {"text": rule(key)})


def run():
    store = InMemoryStore()
    remember(store)
    arms = {"no memory": [],
            "raw episodes": [i.value["text"] for i in
                             store.search(("memory", "episodes"))],
            "verifier rules": [i.value["text"] for i in
                               store.search(("memory", "rules"))]}
    lines = [f"{'memory shown':<16}{'chars':>6}  "
             + "  ".join(f"{t['id']} {SHORT[k]:<10}" for k, t, _ in HELD_OUT)]
    for name, shown in arms.items():
        cells, passed = [], 0
        for _, task, listed in HELD_OUT:
            result = handle(Controller(listed), task, LangChainModel(),
                            lessons=shown, max_revisions=0)
            passed += result["first_pass"]
            cells.append("pass" if result["first_pass"] else "blocked")
        lines.append(f"{name:<16}{len(' '.join(shown)):>6}  "
                     + "  ".join(f"{c:<13}" for c in cells)
                     + f"{passed}/{len(HELD_OUT)}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
