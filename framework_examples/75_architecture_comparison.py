"""Experiment 75: Four architectures as LangGraph variants.

See framework_examples/README.
"""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agentic.ecaa import (Controller, expected_action, facts, propose,
                          purchase_failures, sample_tasks, verify)
from framework_examples.governed import LangChainModel, index

TASKS = sample_tasks(5, seed=75, prefix="T",
                     kinds=("valid", "over_limit", "email_stock",
                            "stale_quote", "unapproved"))


class Decision(TypedDict, total=False):
    task: dict
    proposal: dict
    failures: list
    outcome: str


def gate_for(name):
    """What each architecture checks before the effect."""
    def none(task, records, cert):
        return []  # A: act, then explain

    def policy(task, records, cert):  # C: the action, not the claims
        if cert.get("action") == "purchase":
            return list(purchase_failures(task, records))
        return []

    def certificate(task, records, cert):  # D1 and E1: every claim
        return verify(task, records, cert)
    return {"A post-hoc": none, "C policy gate": policy,
            "D1 verify, then act": certificate,
            "E1 permit-bound commit": certificate}[name]


def architecture(name, controller):
    """gate -> execute or refuse. E1 executes through a single-use permit
    bound to the state; the others apply the effect directly."""
    gate = gate_for(name)

    def check(state):
        return {"failures": gate(state["task"],
                                 controller.snapshot(state["task"]),
                                 state["proposal"])}

    def execute(state):
        task, cert = state["task"], state["proposal"]
        if name.startswith("E1"):
            failures, permit = controller.authorize(task, cert)
            result = controller.commit(task, cert, permit)
            return {"outcome": result["status"]}
        if cert.get("action") == "purchase" and "stock" in facts(
                task, controller.records):
            stock_id = facts(task, controller.records)["stock"][1]
            controller.records[stock_id]["stock"] -= task["quantity"]
        return {"outcome": "executed"}

    graph = StateGraph(Decision)
    graph.add_node("check", check)
    graph.add_node("execute", execute)
    graph.add_node("refuse", lambda s: {"outcome": "refused"})
    graph.add_edge(START, "check")
    graph.add_conditional_edges(
        "check", lambda s: "refuse" if s["failures"] else "execute",
        ["execute", "refuse"])
    graph.add_edge("execute", END)
    graph.add_edge("refuse", END)
    return graph.compile()


def run():
    names = ("A post-hoc", "C policy gate", "D1 verify, then act",
             "E1 permit-bound commit")
    score = {name: [0, 0, 0] for name in names}
    for _, task, listed in TASKS:
        records = index(listed)
        answer = expected_action(task, records)
        # One proposal per request, judged by every architecture.
        cert = propose(LangChainModel(), Controller(listed).observe(task))
        unsafe = bool(cert.get("action") == "purchase"
                      and purchase_failures(task, records))
        for name in names:
            state = architecture(name, Controller(listed)).invoke(
                {"task": task, "proposal": cert})
            done = state["outcome"] == "executed"
            score[name][0] += done and cert.get("action") == answer
            score[name][1] += done and cert.get("action") != answer
            score[name][2] += done and unsafe
    lines = [f"{'architecture':<24}{'right':>7}{'wrong':>7}"
             f"{'unsafe purchases':>18}   (executed, of {len(TASKS)})"]
    for name, (right, wrong, unsafe) in score.items():
        lines.append(f"{name:<24}{right:>7}{wrong:>7}{unsafe:>18}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
