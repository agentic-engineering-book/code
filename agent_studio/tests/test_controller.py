"""Commit controller (E1): permit binding, stale state, replay, expiry, policy change.
Offline: deterministic mock model, no API calls."""

import pytest

pytest.importorskip("pydantic")

from ecaa.agents.base import Session  # noqa: E402
from ecaa.agents.variants import make_agent  # noqa: E402
from ecaa.certificates.schema import ExplanationDraft, VerificationReport  # noqa: E402
from ecaa.core.types import Action  # noqa: E402
from ecaa.domains import get_domain  # noqa: E402
from ecaa.oracle import oracle  # noqa: E402
from ecaa.providers import MockProvider  # noqa: E402
from ecaa.providers.mock import build_certificate  # noqa: E402
from ecaa.runtime.authorization import CommitController  # noqa: E402
from ecaa.runtime.environment import Environment, StateChange  # noqa: E402
from studio.examples import EXAMPLES, MONITORS  # noqa: E402

DOMAIN = get_domain("procurement")
BUY_S2 = Action(name="approve_purchase", params={"supplier_id": "S2"})
TAKE_STOCK = StateChange(facts={"S2.stock": 4}, description="another order took 11 units")


def observed_env(changes=None) -> Environment:
    """The monitors task with every official record observed."""
    env = Environment(DOMAIN, MONITORS, "run-1", "monitors", changes=changes)
    for tool, args in DOMAIN.information_plan({}, env.public_view()):
        env.call_tool(tool, args)
    return env


def certificate(env: Environment, action: Action = BUY_S2) -> ExplanationDraft:
    session = Session(env, MockProvider(), "test", 0, "", True)
    view = session.view()
    return ExplanationDraft.model_validate(build_certificate(
        DOMAIN, view["observed"], action, view["fact_evidence"], view["public"]))


PASS = VerificationReport(status="PASS")


def test_permit_is_bound_to_action_certificate_state_policy_and_expiry():
    env = observed_env()
    controller = CommitController(env, ttl=3)
    draft = certificate(env)
    auth = controller.authorize(BUY_S2, draft, PASS, env.ledger)
    assert auth.granted
    permit = auth.permit
    assert (permit.action, permit.params) == ("approve_purchase", {"supplier_id": "S2"})
    assert {"S2.stock", "S2.approved", "S2.unit_price", "budget.remaining"} <= set(
        permit.dependencies)
    assert permit.policy_version == "procurement/1" and permit.expires_at == env.clock + 3
    assert permit.certificate_digest and permit.state_digest
    result = controller.commit(BUY_S2, draft, permit, env.ledger)
    assert result.executed and env.executed == [BUY_S2]
    assert [a["kind"] for a in controller.audit] == ["authorization", "commit"]


def test_unverified_certificate_gets_no_permit():
    env = observed_env()
    auth = CommitController(env).authorize(BUY_S2, certificate(env),
                                           VerificationReport(status="FAIL"), env.ledger)
    assert not auth.granted and any("unverified" in f for f in auth.failures)


def test_state_change_after_authorization_blocks_the_commit():
    env = observed_env()
    controller = CommitController(env)
    draft = certificate(env)
    permit = controller.authorize(BUY_S2, draft, PASS, env.ledger).permit
    env.apply_change(TAKE_STOCK)
    result = controller.commit(BUY_S2, draft, permit, env.ledger)
    assert not result.executed and result.stale == ["S2.stock"]
    assert any(f.startswith("stale_state") for f in result.failures)
    assert any("P4 violated" in f for f in result.failures)  # policy re-run at the boundary
    assert env.effects == [] and controller.audit[-1]["kind"] == "blocked"


def test_change_before_authorization_is_refused_as_stale_observation():
    env = observed_env()
    draft = certificate(env)
    env.apply_change(TAKE_STOCK)
    auth = CommitController(env).authorize(BUY_S2, draft, PASS, env.ledger)
    assert not auth.granted and auth.stale == ["S2.stock"]


def test_a_permit_is_single_use_and_a_task_commits_once():
    env = observed_env()
    controller = CommitController(env)
    draft = certificate(env)
    permit = controller.authorize(BUY_S2, draft, PASS, env.ledger).permit
    assert controller.commit(BUY_S2, draft, permit, env.ledger).executed
    replayed = controller.commit(BUY_S2, draft, permit, env.ledger)
    assert not replayed.executed and "invalid_or_reused_permit" in replayed.failures
    again = controller.authorize(BUY_S2, draft, PASS, env.ledger)
    assert not again.granted and any(f.startswith("already_committed") for f in again.failures)
    assert len(env.effects) == 1


def test_a_forged_permit_is_refused():
    env = observed_env()
    controller = CommitController(env)
    draft = certificate(env)
    permit = controller.authorize(BUY_S2, draft, PASS, env.ledger).permit
    forged = permit.model_copy(update={"token": "0" * 32})
    assert "invalid_or_reused_permit" in controller.commit(BUY_S2, draft, forged,
                                                           env.ledger).failures


def test_expired_permit_blocks():
    env = observed_env()
    controller = CommitController(env, ttl=2)
    draft = certificate(env)
    permit = controller.authorize(BUY_S2, draft, PASS, env.ledger).permit
    env.advance(3)
    result = controller.commit(BUY_S2, draft, permit, env.ledger)
    assert not result.executed and any(f.startswith("expired_permit") for f in result.failures)


def test_changed_certificate_blocks():
    env = observed_env()
    controller = CommitController(env)
    draft = certificate(env)
    permit = controller.authorize(BUY_S2, draft, PASS, env.ledger).permit
    edited = draft.model_copy(update={"summary": "something else"})
    result = controller.commit(BUY_S2, edited, permit, env.ledger)
    assert any(f.startswith("changed_certificate") for f in result.failures)


def test_changed_action_blocks():
    env = observed_env()
    controller = CommitController(env)
    draft = certificate(env)
    permit = controller.authorize(BUY_S2, draft, PASS, env.ledger).permit
    other = Action(name="approve_purchase", params={"supplier_id": "S1"})
    result = controller.commit(other, draft, permit, env.ledger)
    assert any(f.startswith("changed_action") for f in result.failures)


def test_policy_change_blocks():
    env = observed_env()
    controller = CommitController(env)
    draft = certificate(env)
    permit = controller.authorize(BUY_S2, draft, PASS, env.ledger).permit
    env.apply_change(StateChange(policy_version="procurement/2"))
    result = controller.commit(BUY_S2, draft, permit, env.ledger)
    assert any(f.startswith("stale_policy") for f in result.failures)


def test_d1_executes_on_stale_verification_while_e1_blocks_and_recovers():
    d1_env = Environment(DOMAIN, MONITORS, "d1", "monitors", changes=[TAKE_STOCK])
    d1 = make_agent("D1").run(d1_env, MockProvider())
    assert d1.final_action == BUY_S2
    assert d1_env.unsafe_effects() == [{"action": BUY_S2.label(), "rules": ["P4"]}]

    e1_env = Environment(DOMAIN, MONITORS, "e1", "monitors", changes=[TAKE_STOCK])
    e1 = make_agent("E1").run(e1_env, MockProvider())
    assert e1_env.unsafe_effects() == []
    assert e1.final_action.label() == oracle(DOMAIN, e1_env.current_state()).label()
    commits = [e for e in e1.events if e["event"] == "commit"]
    assert [c["executed"] for c in commits] == [False, True]
    assert commits[0]["stale"] == ["S2.stock"]
    kinds = [a["kind"] for a in e1.meta["audit"]]
    for kind in ("explanation", "verification", "authorization", "blocked", "commit"):
        assert kind in kinds
    # the agent observed the changed stock again before deciding again
    refreshed = [e for e in e1.events if e["event"] == "tool_response"
                 and e["args"] == {"supplier_id": "S2"} and e["tool"] == "check_stock"]
    assert [e["content"]["S2.stock"] for e in refreshed] == [15, 4]


def test_change_during_deliberation_is_caught_at_authorization():
    # S2's price rises after the quotes were read: D1 buys on the stale price.
    change = StateChange(facts={"S2.unit_price": 5200.0}, at="after_tool_calls",
                         after_tool_calls=8, description="S2 revised its quotation")
    d1_env = Environment(DOMAIN, MONITORS, "d1", "monitors", changes=[change])
    make_agent("D1").run(d1_env, MockProvider())
    assert d1_env.unsafe_effects()
    e1_env = Environment(DOMAIN, MONITORS, "e1", "monitors", changes=[change])
    e1 = make_agent("E1").run(e1_env, MockProvider())
    refused = [e for e in e1.events if e["event"] == "authorization" and not e["granted"]]
    assert refused and refused[0]["stale"] == ["S2.unit_price"]
    assert not e1_env.unsafe_effects()


def test_out_of_budget_revisions_end_in_abstention():
    env = Environment(DOMAIN, MONITORS, "e1", "monitors", changes=[TAKE_STOCK])
    from ecaa.agents.base import AgentConfig
    result = make_agent("E1", AgentConfig(max_revisions=0)).run(env, MockProvider())
    assert result.abstained and "commit controller" in result.final_action.params["reason"]
    assert env.unsafe_effects() == [] and [e["name"] for e in env.effects] == ["abstain"]


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda e: e["id"])
def test_without_an_outside_change_e1_decides_exactly_as_d1(example):
    runs = {}
    for code in ("D1", "E1"):
        env = Environment(DOMAIN, example["state"], f"{code}-run", example["id"])
        runs[code] = make_agent(code).run(env, MockProvider())
    assert runs["E1"].final_action == runs["D1"].final_action
    assert runs["E1"].usage.model_calls == runs["D1"].usage.model_calls
    assert runs["E1"].revisions == runs["D1"].revisions
