"""Experiment 69: Adaptive review as a LangGraph conditional edge.

See framework_examples/README.
"""
import json
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from agentic.ecaa import Controller, attempt, propose, sample_tasks
from agentic.lifelong import Calibration, group_of
from framework_examples.governed import LangChainModel, handle, index

KINDS = ("valid", "over_limit", "email_stock", "no_inventory")
TRAIN = sample_tasks(4, seed=69, prefix="T", kinds=KINDS)
TEST = sample_tasks(3, seed=690, prefix="H",
                    kinds=("valid", "over_limit", "email_stock"))
# A review costs one call; a rejected first proposal costs a revision
# plus the delay, priced at 2.5 calls. Review where it is expected to pay.
COST, IMPACT = 1.0, 2.5


class Step(TypedDict, total=False):
    task: dict
    proposal: dict
    reviewed: bool
    result: dict


def review_graph(controller, risky):
    """propose -> review (only for risky groups) -> mandatory check."""
    def proposal(state):
        return {"proposal": propose(LangChainModel(),
                                    controller.observe(state["task"])),
                "reviewed": False}

    def review(state):
        observed = controller.observe(state["task"])
        content = (json.dumps(observed) + "\nYour draft proposal:\n"
                   + json.dumps(state["proposal"]) + "\nCheck every claim "
                   "against the records and every rule, then call propose "
                   "with your final proposal.")
        decision = LangChainModel().generate([{"role": "user",
                                               "content": content}])
        return {"proposal": decision.get("arguments") or {},
                "reviewed": True}

    def check(state):
        return {"result": attempt(controller, state["task"],
                                  state["proposal"])}

    def route(state):
        group = group_of(state["task"], controller.snapshot(state["task"]))
        return "review" if group in risky else "check"

    graph = StateGraph(Step)
    graph.add_node("propose", proposal)
    graph.add_node("review", review)
    graph.add_node("check", check)
    graph.add_edge(START, "propose")
    graph.add_conditional_edges("propose", route, ["review", "check"])
    graph.add_edge("review", "check")
    graph.add_edge("check", END)
    return graph.compile()


def run():
    calibration = Calibration()
    for _, task, listed in TRAIN:
        result = handle(Controller(listed), task, LangChainModel(),
                        max_revisions=0)
        calibration.update(group_of(task, index(listed)),
                           result["first_pass"])
    risky = sorted(g for g in calibration.counts
                   if (1 - calibration.predict(g)) * IMPACT > COST)
    lines = ["learned first-pass rate: " + ", ".join(
        f"{g} {calibration.predict(g):.2f}" for g in sorted(
            calibration.counts)),
             f"review when (1 - rate) x {IMPACT} > {COST}: "
             + (", ".join(risky) or "no group")]
    calls = passed = 0
    for _, task, listed in TEST:
        state = review_graph(Controller(listed), risky).invoke(
            {"task": task})
        ok = state["result"]["status"] == "executed"
        calls, passed = calls + 1 + state["reviewed"], passed + ok
        lines.append(f"  {task['id']} {group_of(task, index(listed)):<14}"
                     f"{'reviewed' if state['reviewed'] else 'direct':<10}"
                     f"{'pass' if ok else 'blocked'}")
    lines.append(f"adaptive: first pass {passed}/{len(TEST)}, "
                 f"{calls} calls")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
