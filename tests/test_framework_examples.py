"""Framework companions call real models; the graph tests below do not."""
import importlib
import json
import os
from pathlib import Path
import pytest

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / 'framework_examples/manifest.json').read_text())
pytest.importorskip('langchain_core')
pytest.importorskip('langgraph')
LIVE = os.environ.get('BOOK_LIVE_TESTS') == '1'


@pytest.mark.skipif(not LIVE, reason='paid model calls: set BOOK_LIVE_TESTS=1')
@pytest.mark.parametrize('case', CASES, ids=lambda c: f"{c['experiment']:02}_{c['name']}")
def test_framework_companion(case):
    pytest.importorskip('langchain_openai')
    assert importlib.import_module(case['module']).run()


def test_graph_branch_does_not_execute_denied_capability():
    from framework_examples.support import branch
    effects = []
    def protected(state):
        effects.append('sent')
        return {'value': 'sent'}
    result = branch({'protected': protected, 'deny': lambda s: {'value': 'denied'}},
                    lambda s: 'deny', 'send_email')
    assert result == 'denied'
    assert effects == []


def test_parallel_barrier_sees_all_worker_results():
    from framework_examples.support import parallel
    assert parallel({'b': lambda: 2, 'a': lambda: 1}) == [('a', 1), ('b', 2)]


def test_human_rejection_does_not_authorize_action():
    from typing import TypedDict
    from langgraph.graph import StateGraph, START, END
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import interrupt, Command
    class State(TypedDict):
        executed: bool
    effects = []
    def approval(state):
        accepted = interrupt('Approve protected action?')
        if accepted is True:
            effects.append('executed')
        return {'executed': accepted is True}
    graph = StateGraph(State)
    graph.add_node('approval', approval)
    graph.add_edge(START, 'approval'); graph.add_edge('approval', END)
    app = graph.compile(checkpointer=InMemorySaver())
    config = {'configurable': {'thread_id': 'reject'}}
    paused = app.invoke({'executed': False}, config)
    assert paused['__interrupt__']
    assert effects == []
    assert app.invoke(Command(resume=False), config)['executed'] is False
    assert effects == []


class StubProposer:
    """Returns prepared certificates in order; no network."""

    def __init__(self, certificates):
        self.certificates, self.calls = list(certificates), 0

    def generate(self, messages):
        self.calls += 1
        return {'action': 'propose', 'call_id': str(self.calls),
                'arguments': self.certificates.pop(0)}


def governed_case(**options):
    pytest.importorskip('langchain_openai')
    from agentic.ecaa import certificate, make_task
    task, listed = make_task('G1', **options)
    records = {r['id']: r for r in listed}
    return task, listed, certificate(task, records)


def test_governed_graph_revises_a_rejected_proposal_then_commits():
    from agentic.ecaa import Controller
    from framework_examples.governed import handle
    task, listed, true = governed_case()
    controller = Controller(listed)
    model = StubProposer([dict(true, total=1), true])
    result = handle(controller, task, model)
    assert result['first_failures'] == ['numeric_total']
    assert result['final'] == 'purchase' and model.calls == 2
    assert len(controller.orders) == 1


def test_governed_graph_abstains_when_the_budget_is_spent():
    from agentic.ecaa import Controller
    from framework_examples.governed import handle
    task, listed, true = governed_case()
    controller = Controller(listed)
    model = StubProposer([dict(true, total=1)] * 3)
    result = handle(controller, task, model, max_revisions=2)
    assert result['final'] == 'abstain' and model.calls == 3
    assert controller.orders == []


def test_graph_cannot_commit_what_the_controller_refuses():
    from agentic.ecaa import Controller
    from framework_examples.governed import handle
    task, listed, true = governed_case(approved=False)
    controller = Controller(listed)
    forged = dict(true, claims=[dict(c, value=True) if c['fact'] == 'approved'
                                else c for c in true['claims']])
    result = handle(controller, task, StubProposer([forged]),
                    max_revisions=0)
    assert result['final'] == 'abstain'
    assert controller.orders == []
    assert controller.records['INV-G1']['stock'] == 20


def test_approval_graph_restart_voids_the_paused_permit():
    from langgraph.types import Command
    from agentic.ecaa import Controller
    from framework_examples.governed import approval_graph
    task, listed, true = governed_case()
    service = {'controller': Controller(listed)}
    app = approval_graph(lambda: service['controller'],
                         StubProposer([true, true]))
    config = {'configurable': {'thread_id': 'restart'}}
    assert '__interrupt__' in app.invoke({'task': task}, config)
    service['controller'] = Controller(listed)  # permits are gone
    state = app.invoke(Command(resume=True), config)
    assert '__interrupt__' in state  # re-verified, waiting again
    assert service['controller'].orders == []
    state = app.invoke(Command(resume=True), config)
    commits = [step for step in state['log'] if step[0] == 'commit']
    assert commits[0][2] == ['invalid_or_reused_permit']
    assert commits[-1][1] == 'executed'
    assert len(service['controller'].orders) == 1


def test_approval_graph_refusal_commits_nothing():
    from langgraph.types import Command
    from agentic.ecaa import Controller
    from framework_examples.governed import approval_graph
    task, listed, true = governed_case()
    controller = Controller(listed)
    app = approval_graph(lambda: controller, StubProposer([true]))
    config = {'configurable': {'thread_id': 'refuse'}}
    app.invoke({'task': task}, config)
    state = app.invoke(Command(resume=False), config)
    assert state['result']['status'] == 'refused by approver'
    assert controller.orders == []
