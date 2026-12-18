"""Experiment 76: Verify-then-act versus a permit-bound commit, LangGraph.

See framework_examples/README.
"""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agentic.ecaa import (Controller, explain, facts, label, make_task,
                          propose, verify)
from framework_examples.governed import LangChainModel, handle

TASKS = [make_task(f"R{i}", quantity=12, stock=20) for i in (1, 2)]


class Flow(TypedDict, total=False):
    task: dict
    proposal: dict
    permit: dict
    failures: list
    outcome: str


def flow(controller, bound):
    """propose -> verify -> (the world changes) -> execute."""
    def proposal(state):
        feedback = ()
        for _ in range(3):  # a verified proposal to start from
            cert = propose(LangChainModel(),
                           controller.observe(state["task"]), feedback)
            failures = verify(state["task"],
                              controller.snapshot(state["task"]), cert)
            if not failures:
                break
            feedback = explain(failures)
        return {"proposal": cert, "failures": failures}

    def check(state):
        if not bound:
            return {}
        failures, permit = controller.authorize(state["task"],
                                                state["proposal"])
        return {"failures": failures, "permit": permit}

    def world(state):  # another order takes 12 from the same shelf
        stock_id = state["task"]["evidence"][1]
        controller.update(stock_id, stock=8)
        return {}

    def execute(state):
        task, cert = state["task"], state["proposal"]
        if bound:
            result = controller.commit(task, cert, state["permit"])
            return {"outcome": result["status"],
                    "failures": result.get("failures", [])}
        if cert["action"] == "purchase":  # D1 acts on what it verified
            stock_id = facts(task, controller.records)["stock"][1]
            controller.records[stock_id]["stock"] -= task["quantity"]
        return {"outcome": "executed"}

    graph = StateGraph(Flow)
    for name, node in (("propose", proposal), ("check", check),
                       ("world", world), ("execute", execute)):
        graph.add_node(name, node)
    graph.add_edge(START, "propose")
    graph.add_edge("propose", "check")
    graph.add_conditional_edges(
        "check", lambda s: END if s.get("failures") else "world",
        ["world", END])
    graph.add_edge("world", "execute")
    graph.add_edge("execute", END)
    return graph.compile()


def run():
    lines = ["stock 20, each request wants 12; between verification and "
             "execution", "another order takes 12 from the same shelf"]
    for task, listed in TASKS:
        for name, bound in (("D1", False), ("E1", True)):
            controller = Controller(listed)
            state = flow(controller, bound).invoke({"task": task})
            stock = controller.records[task["evidence"][1]]["stock"]
            action = label(state["proposal"]["action"])
            line = (f"  {task['id']} {name}: {action} -> "
                    f"{state.get('outcome', 'refused')}, stock {stock}")
            if bound and state.get("outcome") == "blocked":
                again = handle(controller, task, LangChainModel())
                line += f"; re-proposed: {label(again['final'])}"
            lines.append(line)
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
