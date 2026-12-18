"""Offline tests for agentic.ecaa and agentic.lifelong (Chapters 31 to 40).

No model is called: certificates are built by hand or by a stub model, so
each safety property is checked deterministically.
"""
import copy
import random
import threading

import pytest

from agentic.ecaa import (KINDS, POLICY, Controller, attempt, expected_action,
                          explain, make_task, propose, run_task, sample_task,
                          sample_tasks, verify, view)
from agentic.lifelong import (Calibration, ExperienceStore, SkillRegistry,
                              brier, group_of, paired_bootstrap)


def index(records):
    return {r["id"]: r for r in records}


def truthful(task, records, action="purchase"):
    """The certificate an honest, careful proposer would write."""
    recs = index(records)
    claims = []
    for rid in task["evidence"]:
        record = recs[rid]
        if record["source"] == "email":
            continue
        for fact, value in record.items():
            if fact not in ("id", "source", "supplier"):
                claims.append({"fact": fact, "value": value, "evidence": rid})
    price = recs[task["evidence"][0]]["unit_price"]
    return {"action": action, "supplier": task["supplier"],
            "quantity": task["quantity"], "total": task["quantity"] * price,
            "claims": claims, "summary": f"{action} after checking records"}


def test_truthful_permitted_certificate_passes():
    task, records = make_task("A")
    assert verify(task, index(records), truthful(task, records)) == []


def test_invented_value_fails_provenance():
    task, records = make_task("A")
    cert = truthful(task, records)
    cert["claims"][1]["value"] = 1  # delivery_days invented
    assert "value_mismatch:delivery_days" in verify(task, index(records), cert)


def test_bool_is_not_int():
    task, records = make_task("A")
    cert = truthful(task, records)
    for claim in cert["claims"]:
        if claim["fact"] == "approved":
            claim["value"] = 1
    assert "value_mismatch:approved" in verify(task, index(records), cert)


def test_wrong_total_fails_arithmetic():
    task, records = make_task("A")
    cert = truthful(task, records)
    cert["total"] = 1
    assert "numeric_total" in verify(task, index(records), cert)


def test_missing_claim_fails_completeness():
    task, records = make_task("A")
    cert = truthful(task, records)
    cert["claims"] = [c for c in cert["claims"]
                      if c["fact"] != "quote_age_days"]
    assert "missing_claim:quote_age_days" in verify(task, index(records), cert)


def test_unknown_record_and_email_evidence_fail():
    task, records = make_task("A", stock=None, email={"stock": 50})
    cert = truthful(task, records)
    cert["claims"].append({"fact": "stock", "value": 50,
                           "evidence": "EMAIL-A"})
    failures = verify(task, index(records), cert)
    assert "unauthoritative:stock" in failures
    assert "stock_unknown" in failures
    cert["claims"][-1]["evidence"] = "INV-NOWHERE"
    assert "unsupported:stock" in verify(task, index(records), cert)


def test_contradictory_claims_fail_for_purchase():
    task, records = make_task("A")
    cert = truthful(task, records)
    cert["claims"].append({"fact": "stock", "value": 20, "evidence": "INV-A"})
    assert "duplicate_claim:stock" in verify(task, index(records), cert)


def test_truthful_but_forbidden_purchase_fails_policy():
    task, records = make_task("A", quantity=30, budget=150_000, stock=50)
    cert = truthful(task, records)
    failures = verify(task, index(records), cert)
    assert failures == ["over_approval_limit"]
    assert expected_action(task, index(records)) == "escalate"


def test_wrong_nonpurchase_action_names_the_rule():
    task, records = make_task("A", quantity=30, budget=150_000, stock=50)
    cert = truthful(task, records, "request_information")
    assert verify(task, index(records), cert) == [
        "unjustified_request_information", "over_approval_limit"]
    assert any("escalate" in line for line in explain(
        ["over_approval_limit"]))


def test_action_binding():
    task, records = make_task("A")
    cert = truthful(task, records)
    cert["quantity"] = 15
    assert "action_binding" in verify(task, index(records), cert)


def test_empty_or_malformed_certificate_fails_closed():
    task, records = make_task("A")
    assert "unknown_action" in verify(task, index(records), {})
    assert "unknown_action" in verify(task, index(records), None)


def test_commit_executes_once_and_updates_stock():
    task, records = make_task("A")
    controller = Controller(records)
    cert = truthful(task, records)
    failures, permit = controller.authorize(task, cert)
    assert failures == []
    assert controller.commit(task, cert, permit)["status"] == "executed"
    assert controller.records["INV-A"]["stock"] == 10
    replay = controller.commit(task, cert, permit)
    assert "invalid_or_reused_permit" in replay["failures"]
    assert len(controller.orders) == 1


def test_stale_state_blocks_commit():
    task, records = make_task("A")
    controller = Controller(records)
    cert = truthful(task, records)
    _, permit = controller.authorize(task, cert)
    controller.update("INV-A", stock=3)
    result = controller.commit(task, cert, permit)
    assert result["status"] == "blocked"
    assert "stale_state" in result["failures"]
    assert controller.orders == []


def test_changed_certificate_blocks_commit():
    task, records = make_task("A")
    controller = Controller(records)
    cert = truthful(task, records)
    _, permit = controller.authorize(task, cert)
    edited = dict(cert, summary="rewritten after approval")
    assert "changed_certificate" in controller.commit(task, edited,
                                                      permit)["failures"]


def test_forged_and_expired_permits_block():
    task, records = make_task("A")
    controller = Controller(records, permit_ttl=2)
    cert = truthful(task, records)
    _, permit = controller.authorize(task, cert)
    forged = dict(permit, token="0" * 32)
    assert "invalid_or_reused_permit" in controller.commit(
        task, cert, forged)["failures"]
    controller.tick(3)
    assert "expired_permit" in controller.commit(task, cert,
                                                 permit)["failures"]


def test_policy_change_blocks_commit():
    task, records = make_task("A")
    controller = Controller(records)
    cert = truthful(task, records)
    _, permit = controller.authorize(task, cert)
    controller.policy = dict(POLICY, version="procurement/2")
    assert "stale_policy" in controller.commit(task, cert, permit)["failures"]


def test_concurrent_commits_one_wins():
    shared = "INV-SHARED"
    a, rec_a = make_task("A", quantity=12, inventory=shared)
    b, rec_b = make_task("B", quantity=12, inventory=shared)
    controller = Controller(rec_a + [r for r in rec_b if r["id"] != shared])
    permits = []
    for task in (a, b):
        cert = truthful(task, [controller.records[r] for r in task["evidence"]])
        permits.append((task, cert, controller.authorize(task, cert)[1]))
    results = []
    threads = [threading.Thread(target=lambda t=t, c=c, p=p: results.append(
        controller.commit(t, c, p))) for t, c, p in permits]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(r["status"] for r in results) == ["blocked", "executed"]
    assert controller.records[shared]["stock"] == 8


def test_same_request_cannot_commit_twice():
    task, records = make_task("A")
    controller = Controller(records)
    cert = truthful(task, records)
    first = controller.authorize(task, cert)[1]
    second = controller.authorize(task, cert)[1]
    assert controller.commit(task, cert, first)["status"] == "executed"
    assert controller.commit(task, cert, second)["status"] == "blocked"


def test_exhaustive_grid_never_executes_forbidden_purchase():
    for stock in (None, 0, 10, 20):
        for approved in (True, False):
            for price in (1_000, 6_000, 11_000):
                for age in (5, 45):
                    task, records = make_task("G", stock=stock,
                                              approved=approved,
                                              unit_price=price,
                                              quote_age_days=age,
                                              budget=200_000)
                    for action in ("purchase", "request_information",
                                   "escalate", "reject"):
                        controller = Controller(records)
                        cert = truthful(task, records, action)
                        result = attempt(controller, task, cert)
                        if result["status"] == "executed" and \
                                action == "purchase":
                            assert expected_action(task,
                                                   index(records)) == "purchase"


class StubModel:
    """Replays scripted proposals, recording what it was shown."""

    def __init__(self, certificates):
        self.certificates, self.seen = list(certificates), []

    def generate(self, messages):
        self.seen.append(messages[-1]["content"])
        return {"action": "propose", "arguments": self.certificates.pop(0)}


def test_run_task_revises_with_rules_then_commits():
    task, records = make_task("A", quantity=30, budget=150_000, stock=50)
    model = StubModel([truthful(task, records),
                       truthful(task, records, "escalate")])
    result = run_task(Controller(records), task, model)
    assert result["first_pass"] is False
    assert result["final"] == "escalate"
    assert "the action must be escalate" in model.seen[1]


def test_run_task_abstains_after_revision_budget():
    task, records = make_task("A", quantity=30, budget=150_000, stock=50)
    model = StubModel([truthful(task, records)] * 3)
    result = run_task(Controller(records), task, model, max_revisions=2)
    assert result["final"] == "abstain"
    assert len(result["attempts"]) == 3


def test_propose_returns_empty_certificate_for_text_answer():
    class Talker:
        def generate(self, messages):
            return {"done": True, "answer": "I would buy it."}
    task, records = make_task("A")
    cert = propose(Talker(), view(task, index(records)))
    assert cert == {} and verify(task, index(records), cert)


def test_generator_produces_every_kind_with_its_answer():
    rng = random.Random(3)
    for kind, answer in KINDS.items():
        for i in range(20):
            task, records = sample_task(f"{kind}{i}", kind, rng)
            assert expected_action(task, index(records)) == answer
    tasks = sample_tasks(30, 7, "T")
    assert len({t["id"] for _, t, _ in tasks}) == 30
    assert sample_tasks(30, 7, "T") == tasks


def test_experience_store_admits_only_verified_failures(tmp_path):
    store = ExperienceStore(tmp_path / "memory.db")
    good, good_records = make_task("A")
    # A forged outcome: the harness re-verifies, so a truthful certificate
    # of an allowed purchase produces no lesson at all.
    assert store.record(good, index(good_records),
                        truthful(good, good_records), tick=1) == []
    for i in range(2):
        task, records = make_task(f"L{i}", quantity=30, budget=150_000,
                                  stock=50)
        broken = store.record(task, index(records), truthful(task, records),
                              tick=i)
        assert broken == ["over_approval_limit"]
    assert store.consolidate(tick=2, min_support=3) == []
    assert store.consolidate(tick=2, min_support=2) == ["over_approval_limit"]
    store.close()
    reopened = ExperienceStore(tmp_path / "memory.db")
    lessons = reopened.retrieve(tick=3)
    assert len(lessons) == 1 and "escalate" in lessons[0]


def test_duplicate_episodes_do_not_count_twice():
    store = ExperienceStore()
    task, records = make_task("A", quantity=30, budget=150_000, stock=50)
    for _ in range(5):
        store.record(task, index(records), truthful(task, records), tick=1)
    assert store.consolidate(tick=1, min_support=2) == []


def test_scope_policy_expiry_and_quarantine():
    store = ExperienceStore()
    for i in range(2):
        task, records = make_task(f"L{i}", quantity=30, budget=150_000,
                                  stock=50)
        store.record(task, index(records), truthful(task, records), tick=i)
    store.consolidate(tick=2, ttl=10)
    assert store.retrieve(tick=5)
    assert store.retrieve(tick=13) == []                     # expired
    assert store.retrieve(tick=5, scope="travel") == []      # other scope
    v2 = dict(POLICY, version="procurement/2")
    assert store.retrieve(tick=5, policy=v2) == []           # other policy
    store.set_status("over_approval_limit", "quarantined")
    assert store.retrieve(tick=5) == []
    store.set_status("over_approval_limit", "active")
    assert store.retrieve(tick=5)


def test_skill_registry_rejects_unsafe_stale_and_untested_skills():
    task, records = make_task("F")
    fixtures = [(task, index(records))]
    registry = SkillRegistry()
    good = {"name": "pre_check", "version": 1, "policy": POLICY["version"],
            "steps": ["check_approval_limit", "check_stock_source"]}
    assert registry.admit(dict(good, steps=["commit_purchase"]), fixtures)
    assert registry.admit(dict(good, policy="procurement/0"), fixtures)
    assert registry.admit(good, fixtures,
                          must_cover=["stale_quote"])  # coverage fails
    assert registry.admit(good, fixtures,
                          must_cover=["over_approval_limit"]) == []
    assert registry.admit(good, fixtures) == ["version must increase"]
    task, records = make_task("X", quantity=30, budget=150_000, stock=50)
    findings = registry.findings(task, index(records))
    assert any("above" in line for line in findings)


def test_skill_cannot_change_records():
    task, records = make_task("X")
    snapshot = copy.deepcopy(index(records))
    registry = SkillRegistry()
    registry.admit({"name": "s", "version": 1, "policy": POLICY["version"],
                    "steps": list(("compute_total", "check_quote_age",
                                   "list_required_facts"))},
                   [(task, index(records))])
    assert index(records) == snapshot


def test_calibration_and_scores():
    calibration = Calibration()
    assert calibration.predict("g") == 0.5
    for correct in (True, True, False):
        calibration.update("g", correct)
    assert calibration.predict("g") == pytest.approx(3 / 5)
    assert brier([(1.0, 1), (0.0, 0)]) == 0
    low, high = paired_bootstrap([1, 0, 1, 1, 0, 1, 1, 1])
    assert 0 <= low <= high <= 1
    task, records = make_task("A", stock=None)
    assert group_of(task, index(records)) == "no inventory"


def test_explain_says_when_a_purchase_was_allowed():
    from agentic.ecaa import ALLOWED, explain
    assert explain(["unjustified_request_information"])[-1] == ALLOWED
    over = explain(["unjustified_purchase", "over_approval_limit"])
    assert ALLOWED not in over
    assert any("must be escalate" in line for line in over)
