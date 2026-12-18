"""Experiment 62: The commit boundary, LangGraph interrupt.

See framework_examples/README.
"""
from langgraph.types import Command

from agentic.ecaa import Controller, label, make_task
from framework_examples.governed import LangChainModel, approval_graph


def status(state):
    result = state.get("result") or {}
    failures = ", ".join(result.get("failures", [])[:3])
    return f"{result.get('status', 'no result')} {failures}".rstrip()


def run():
    lines = []
    task, listed = make_task("R62", quantity=10, stock=20)
    controller = Controller(listed)
    app = approval_graph(lambda: controller, LangChainModel())
    config = {"configurable": {"thread_id": "R62"}}
    paused = app.invoke({"task": task}, config)
    if "__interrupt__" not in paused:
        return [f"no purchase to approve: {status(paused)}"]
    permit = paused["permit"]
    lines.append(f"R62: model proposes {label(paused['proposal']['action'])};"
                 " paused for approval with a permit")
    controller.update("INV-R62", stock=4)  # another order took 16
    lines.append("while paused, inventory falls from 20 to 4")
    resumed = app.invoke(Command(resume=True), config)
    first = next(step for step in resumed["log"] if step[0] == "commit")
    lines.append(f"approved and resumed: commit {first[1]} "
                 f"({', '.join(first[2][:2])})")
    lines.append(f"re-proposed from the current state: "
                 f"{label(resumed['proposal']['action'])} -> {status(resumed)}")
    replay = controller.commit(task, paused["proposal"], permit)
    lines.append(f"replaying the old permit: {replay['status']} "
                 f"{', '.join(replay['failures'][:2])}")

    task, listed = make_task("R63", quantity=10, stock=20)
    controller = Controller(listed)
    app = approval_graph(lambda: controller, LangChainModel())
    config = {"configurable": {"thread_id": "R63"}}
    paused = app.invoke({"task": task}, config)
    if "__interrupt__" in paused:
        done = app.invoke(Command(resume=True), config)
        lines.append(f"R63: approved with nothing changed -> {status(done)};"
                     f" orders {len(controller.orders)}, stock "
                     f"{controller.records['INV-R63']['stock']}")
    else:
        lines.append(f"R63: {status(paused)}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
