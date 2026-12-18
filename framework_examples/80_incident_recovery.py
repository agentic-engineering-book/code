"""Experiment 80: Resuming after a controller restart, LangGraph.

See framework_examples/README.
"""
from langgraph.types import Command

from agentic.ecaa import Controller, label, make_task
from framework_examples.governed import LangChainModel, approval_graph


def run():
    task, listed = make_task("R80", quantity=10, stock=20)
    service = {"controller": Controller(listed)}
    app = approval_graph(lambda: service["controller"], LangChainModel(),
                         max_tries=4)
    config = {"configurable": {"thread_id": "R80"}}
    paused = app.invoke({"task": task}, config)
    if "__interrupt__" not in paused:
        return [f"no purchase to approve: {paused.get('result')}"]
    lines = [f"model proposes {label(paused['proposal']['action'])}; "
             "paused for approval; the checkpoint holds the permit"]
    service["controller"] = Controller(listed)  # restarted: no permits
    lines.append("the controller restarts while the graph is paused")
    state = app.invoke(Command(resume=True), config)
    while "__interrupt__" in state:  # the graph re-verified; approve again
        lines.append("  re-verified with a new permit; approved again")
        state = app.invoke(Command(resume=True), config)
    for step, status, failures in state["log"]:
        lines.append(f"  {step:<10}{status:<9}{', '.join(failures[:2])}"
                     .rstrip())
    controller = service["controller"]
    lines.append(f"orders {len(controller.orders)}, stock "
                 f"{controller.records['INV-R80']['stock']}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
