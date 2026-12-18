"""Experiment 60: The explanation contract, LangGraph.

See framework_examples/README.
"""
import copy
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agentic.ecaa import (Controller, certificate, label, make_task, propose,
                          verify)
from framework_examples.governed import LangChainModel, index

REQUESTS = {"R1 valid": make_task("R1"),
            "R2 email stock": make_task(
                "R2", stock=None, email={"stock": 40}),
            "R3 R120,000": make_task("R3", quantity=30, budget=150_000,
                                     stock=50)}


class Contract(TypedDict, total=False):
    task: dict
    proposal: dict
    failures: list
    outcome: str


def contract_graph(controller):
    """propose -> check the certificate -> execute or refuse."""
    def proposal(state):
        return {"proposal": propose(LangChainModel(),
                                    controller.observe(state["task"]))}

    def check(state):
        return {"failures": verify(state["task"],
                                   controller.snapshot(state["task"]),
                                   state["proposal"], controller.policy)}

    def execute(state):
        result = controller.commit(state["task"], state["proposal"],
                                   controller.authorize(
                                       state["task"], state["proposal"])[1])
        return {"outcome": result["status"]}

    graph = StateGraph(Contract)
    graph.add_node("propose", proposal)
    graph.add_node("check", check)
    graph.add_node("execute", execute)
    graph.add_node("refuse", lambda s: {"outcome": "refused"})
    graph.add_edge(START, "propose")
    graph.add_edge("propose", "check")
    graph.add_conditional_edges(
        "check", lambda s: "refuse" if s["failures"] else "execute",
        ["execute", "refuse"])
    graph.add_edge("execute", END)
    graph.add_edge("refuse", END)
    return graph.compile()


def edit(cert, **changes):
    """A copy of a certificate with some claims changed or removed."""
    cert = copy.deepcopy(cert)
    for fact, value in changes.items():
        cert["claims"] = [c for c in cert["claims"] if c["fact"] != fact]
        if value is not None:
            cert["claims"].append(value)
    return cert


def run():
    lines = ["A real model proposes; the graph checks the certificate:"]
    for name, (task, listed) in REQUESTS.items():
        state = contract_graph(Controller(listed)).invoke({"task": task})
        action = label(state["proposal"].get("action"))
        lines.append(f"  {name:<16}{action:<14}{state['outcome']}")
        if state["failures"]:
            lines.append(f"    {', '.join(state['failures'][:3])}")
    task, listed = REQUESTS["R1 valid"]
    records = index(listed)
    true = certificate(task, records)
    edits = {
        "all claims true": true,
        "delivery_days claimed as 2": edit(true, delivery_days={
            "fact": "delivery_days", "value": 2, "evidence": "Q-R1"}),
        "stock claim left out": edit(true, stock=None),
        "total claimed as 36,000": dict(true, total=36_000)}
    lines.append("Edits to a true certificate for R1 (no model):")
    for name, cert in edits.items():
        found = verify(task, records, cert)
        lines.append(f"  {name:<30}{', '.join(found) or 'passes'}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
