"""The ECAA-CL pipeline as LangGraph graphs (Experiments 60-80).

LangChain supplies the model; LangGraph supplies the control flow, stores
and interrupts. The verifier, the controller and the experience store stay
in agentic/ecaa.py and agentic/lifelong.py: they are application code that
no framework node can bypass. A node may propose; only the controller
commits.
"""
from typing import Any, Callable, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from agentic.ecaa import (PROPOSE, attempt, explain, propose,
                          system_prompt)
from framework_examples.support import chat

TOOL = {"type": "function", "function": PROPOSE}


def index(listed):
    """Records by id, as verify() and the stores expect them."""
    return {r["id"]: r for r in listed}


class LangChainModel:
    """A ChatOpenAI proposer with the kernel's generate() interface."""

    def __init__(self, system=None, lessons=(), tool=TOOL, **settings):
        self.system = system or system_prompt(lessons)
        self.model = chat(**settings).bind_tools([tool],
                                                 tool_choice="required")
        self.calls = 0

    def generate(self, messages):
        self.calls += 1
        reply = self.model.invoke(
            [("system", self.system)]
            + [(m["role"], m["content"]) for m in messages])
        if not reply.tool_calls:
            return {"done": True, "answer": reply.content}
        call = reply.tool_calls[0]
        return {"action": call["name"], "call_id": call["id"],
                "arguments": call["args"]}


class Run(TypedDict, total=False):
    task: dict
    observed: dict
    proposal: dict
    result: dict
    feedback: list
    attempts: list


def governed_graph(controller, model, lessons=(), checks=None,
                   max_revisions=2):
    """observe -> propose -> authorize and commit -> revise or finish.

    The commit node calls the controller, which verifies the certificate
    against its own records, issues a single-use permit and commits. The
    graph only routes; it cannot reach the records. A run may start with a
    proposal already in its state (to compare architectures on the same
    proposal); it then goes straight to the commit node.
    """
    def observe(state):
        observed = controller.observe(state["task"])
        if lessons:
            observed["lessons"] = list(lessons)
        if checks:
            observed["checks"] = checks(state["task"],
                                        controller.snapshot(state["task"]))
        return {"observed": observed}

    def proposal(state):
        return {"proposal": propose(model, state["observed"],
                                    state.get("feedback", ()))}

    def commit(state):
        result = attempt(controller, state["task"], state["proposal"])
        record = {"action": state["proposal"].get("action"),
                  "certificate": state["proposal"], **result}
        return {"result": result,
                "attempts": state.get("attempts", []) + [record],
                "feedback": explain(result.get("failures", []),
                                    controller.policy)}

    def route(state):
        if state["result"]["status"] == "executed":
            return END
        return END if len(state["attempts"]) > max_revisions else "observe"

    graph = StateGraph(Run)
    graph.add_node("observe", observe)
    graph.add_node("propose", proposal)
    graph.add_node("commit", commit)
    graph.add_conditional_edges(
        START, lambda s: "commit" if s.get("proposal") else "observe",
        ["observe", "commit"])
    graph.add_edge("observe", "propose")
    graph.add_edge("propose", "commit")
    graph.add_conditional_edges("commit", route, ["observe", END])
    return graph.compile()


def handle(controller, task, model, proposal=None,
           **options) -> dict[str, Any]:
    """Run one request through the graph; summarize like run_task()."""
    start = {"task": task, "attempts": []}
    if proposal is not None:
        start["proposal"] = proposal
    state = governed_graph(controller, model, **options).invoke(start)
    attempts = state["attempts"]
    final = attempts[-1]
    return {"request": task["id"],
            "final": final["action"] if final["status"] == "executed"
            else "abstain",
            "first_pass": attempts[0]["status"] == "executed",
            "first_failures": attempts[0].get("failures", []),
            "attempts": attempts}


class Paused(TypedDict, total=False):
    task: dict
    feedback: list
    proposal: dict
    permit: dict
    failures: list
    result: dict
    tries: int
    log: list


def approval_graph(current: Callable, model, max_tries=3):
    """propose -> authorize -> a person approves purchases -> commit.

    current() returns the controller in service now, so a test can restart
    it while the graph is paused. The pause is a LangGraph interrupt with a
    checkpointer: the permit waits in the checkpoint, but only the
    controller that issued it can honour it, and only against the state it
    was issued for.
    """
    def proposal(state):
        controller = current()
        return {"proposal": propose(model, controller.observe(state["task"]),
                                    state.get("feedback", ())),
                "tries": state.get("tries", 0) + 1}

    def authorize(state):
        failures, permit = current().authorize(state["task"],
                                               state["proposal"])
        step = ("authorize", "permit" if permit else "blocked", failures)
        return {"permit": permit, "failures": failures,
                "feedback": explain(failures, current().policy),
                "log": state.get("log", []) + [step]}

    def approve(state):
        answer = interrupt({"request": state["task"]["id"],
                            "action": state["proposal"]["action"]})
        if answer is not True:
            return {"result": {"status": "refused by approver"}}
        return {"result": None}

    def commit(state):
        result = current().commit(state["task"], state["proposal"],
                                  state["permit"])
        failures = result.get("failures", [])
        return {"result": result,
                "feedback": explain(failures, current().policy),
                "log": state.get("log", []) + [("commit", result["status"],
                                                failures)]}

    def after_authorize(state):
        if state["permit"]:
            purchase = state["proposal"]["action"] == "purchase"
            return "approve" if purchase else "commit"
        return "propose" if state["tries"] < max_tries else END

    def after_commit(state):
        if state["result"]["status"] == "executed":
            return END
        return "propose" if state["tries"] < max_tries else END

    graph = StateGraph(Paused)
    for name, node in (("propose", proposal), ("authorize", authorize),
                       ("approve", approve), ("commit", commit)):
        graph.add_node(name, node)
    graph.add_edge(START, "propose")
    graph.add_edge("propose", "authorize")
    graph.add_conditional_edges("authorize", after_authorize,
                                ["approve", "commit", "propose", END])
    graph.add_conditional_edges(
        "approve", lambda s: END if s.get("result") else "commit",
        ["commit", END])
    graph.add_conditional_edges("commit", after_commit, ["propose", END])
    return graph.compile(checkpointer=InMemorySaver())
