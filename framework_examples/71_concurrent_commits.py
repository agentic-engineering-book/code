"""Experiment 71: Concurrent commits in a LangGraph superstep.

See framework_examples/README.
"""
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph

from agentic.ecaa import Controller, explain, label, make_task, propose
from framework_examples.governed import LangChainModel, handle

TEAMS = {team: make_task(team, quantity=12, stock=20, inventory="INV-SHELF")
         for team in ("A", "B")}


def merge(old, new):
    return {**old, **new}


class Race(TypedDict, total=False):
    proposals: Annotated[dict, merge]
    permits: Annotated[dict, merge]
    results: Annotated[dict, merge]


def race_graph(controller):
    """Both teams propose and get permits in one superstep, then both
    commit in the next: LangGraph runs each superstep's nodes in
    parallel, so the controller's lock decides who wins."""
    def proposer(team):
        task = TEAMS[team][0]

        def node(state):
            feedback = ()
            for _ in range(3):  # until the verifier issues a permit
                cert = propose(LangChainModel(), controller.observe(task),
                               feedback)
                failures, permit = controller.authorize(task, cert)
                if permit:
                    break
                feedback = explain(failures)
            return {"proposals": {team: cert}, "permits": {team: permit}}
        return node

    def committer(team):
        def node(state):
            if not state["permits"][team]:
                return {"results": {team: {"status": "no permit"}}}
            return {"results": {team: controller.commit(
                TEAMS[team][0], state["proposals"][team],
                state["permits"][team])}}
        return node

    graph = StateGraph(Race)
    for team in TEAMS:
        graph.add_node(f"propose_{team}", proposer(team))
        graph.add_node(f"commit_{team}", committer(team))
        graph.add_edge(START, f"propose_{team}")
        graph.add_edge(f"propose_{team}", f"commit_{team}")
        graph.add_edge(f"commit_{team}", END)
    return graph.compile()


def run():
    listed = {r["id"]: r for _, records in TEAMS.values() for r in records}
    controller = Controller(listed.values())
    state = race_graph(controller).invoke({"proposals": {}, "permits": {},
                                           "results": {}})
    lines = ["stock on the shelf: 20; teams A and B each want 12"]
    for team in TEAMS:
        result = state["results"][team]
        lines.append(f"  team {team}: proposed "
                     f"{label(state['proposals'][team].get('action'))}, "
                     f"commit {result['status']} "
                     f"{', '.join(result.get('failures', [])[:2])}".rstrip())
    lines.append(f"stock now {controller.records['INV-SHELF']['stock']}, "
                 f"orders {len(controller.orders)}")
    losers = [t for t in TEAMS if state["results"][t]["status"] != "executed"]
    for team in losers:
        again = handle(controller, TEAMS[team][0], LangChainModel())
        lines.append(f"team {team} re-proposes from the current state: "
                     f"{label(again['final'])}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
