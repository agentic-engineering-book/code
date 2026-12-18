"""Experiment 73 (Chapter 38): The rule changes; old lessons must not follow."""
from agentic.live import OpenAIModel
from agentic.ecaa import (POLICY, PROPOSE, Controller, expected_action, label,
                          make_task, run_task, system_prompt)
from agentic.lifelong import ExperienceStore

V1 = POLICY  # orders above R100,000 are escalated
# Learn the v1 limit first: two orders above R100,000.
OLD = [make_task(f"T{i}", quantity=30, unit_price=p, budget=200_000,
                 stock=60) for i, p in ((1, 4_000), (2, 4_500))]
DRIFTS = {  # the new policy, and orders whose answer the change decides
    "limit lowered to R50,000": (
        dict(POLICY, version="procurement/2a", approval_limit=50_000),
        [(15, 4_000), (20, 3_500), (18, 4_500), (16, 4_200)]),
    "limit raised to R150,000": (
        dict(POLICY, version="procurement/2b", approval_limit=150_000),
        [(30, 4_000), (25, 4_800), (28, 4_500), (32, 3_900)])}


def agent():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


def stream(store, tasks, policy, lookup, tick):
    """Act on each task, learn from it, and report the first proposal."""
    rows = []
    for task, listed in tasks:
        lessons = lookup(store, tick)
        result = run_task(Controller(listed, policy), task, agent(),
                          lessons=lessons)
        store.record(task, {r["id"]: r for r in listed},
                     result["attempts"][0]["certificate"], tick,
                     policy=policy)
        store.consolidate(tick, policy=policy)
        answer = expected_action(task, {r["id"]: r for r in listed}, policy)
        rows.append((task["id"], answer, result["attempts"][0]["action"],
                     result["first_pass"], lessons))
        tick += 1
    return rows


for drift, (v2, orders) in DRIFTS.items():
    print(f"== {drift}")
    new = [make_task(f"N{i}", quantity=q, unit_price=p, budget=200_000,
                     stock=60) for i, (q, p) in enumerate(orders, 1)]
    lookups = {  # which lessons the agent sees while v2 is in force
        "keyed by policy version": lambda s, t: s.retrieve(t, policy=v2),
        "not keyed by version": lambda s, t: (s.retrieve(t, policy=V1)
                                              + s.retrieve(t, policy=v2))}
    for name, lookup in lookups.items():
        store = ExperienceStore()
        stream(store, OLD, V1, lambda s, t: s.retrieve(t, policy=V1), 0)
        print(f"memory {name}:")
        for rid, answer, action, ok, lessons in stream(store, new, v2,
                                                       lookup, 10):
            limits = sorted({w.rstrip(",.") for text in lessons
                             for w in text.split()
                             if w.startswith("R") and w[1:2].isdigit()})
            print(f"  {rid} needs {label(answer):<9} lessons cite "
                  f"{', '.join(limits) or '-':<18} first: "
                  f"{label(action):<12} {'pass' if ok else 'blocked'}")
