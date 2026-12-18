"""Deterministic commit control: the only path from a verified decision to an effect.

After the verifier passes a certificate, ``CommitController.authorize`` issues a
single-use permit bound to

* the action and its parameters,
* a digest of the certificate (the explanation draft),
* a digest of the *current true values* of the facts the action depends on
  (read from the environment, the system of record, not from the model's view),
* the policy version, and
* an expiry on the environment's logical clock.

``commit`` re-checks the permit and the current state and re-runs the mandatory
policy checks at the effect boundary. Any mismatch (stale state, a changed
certificate, a reused permit, expiry, a policy change) blocks the effect.

Limits: one process, one lock, simulated effects. There are no distributed
transactions; the environment's sandbox stands in for the system of record.
"""

from __future__ import annotations

import threading
import uuid
from typing import Any

from pydantic import BaseModel, Field

from ecaa.certificates.schema import (
    ExplanationDraft,
    FactClaim,
    NumericClaim,
    PolicyClaim,
    VerificationReport,
)
from ecaa.core.types import ABSTAIN, Action, content_hash
from ecaa.runtime.environment import Environment
from ecaa.runtime.ledger import EvidenceLedger
from ecaa.verification.constraints import policy_gate
from ecaa.verification.values import PLACEHOLDER, values_equal

DEFAULT_TTL = 5  # logical clock ticks


class Permit(BaseModel):
    token: str
    task_id: str
    run_id: str
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    certificate_digest: str
    dependencies: list[str] = Field(default_factory=list)
    state_digest: str
    policy_version: str
    issued_at: int
    expires_at: int

    def public(self) -> dict[str, Any]:
        """A display copy: the token is shortened so it cannot be replayed from a log."""
        return {**self.model_dump(), "token": self.token[:8] + "…"}


class Authorization(BaseModel):
    granted: bool
    permit: Permit | None = None
    failures: list[str] = Field(default_factory=list)
    stale: list[str] = Field(default_factory=list)   # facts that changed since observed


class CommitResult(BaseModel):
    executed: bool
    outcome: dict[str, Any] = Field(default_factory=dict)
    failures: list[str] = Field(default_factory=list)
    stale: list[str] = Field(default_factory=list)


def certificate_digest(action: Action, draft: ExplanationDraft | None) -> str:
    return content_hash({"action": action.name, "params": action.params,
                         "certificate": (draft or ExplanationDraft()).model_dump()})


class CommitController:
    """Issues permits and performs effects for one task in one environment."""

    def __init__(self, env: Environment, ttl: int = DEFAULT_TTL, listener=None):
        self.env = env
        self.ttl = ttl
        self.listener = listener          # optional callable(kind, **payload)
        self.audit: list[dict[str, Any]] = []
        self._permits: dict[str, Permit] = {}
        self._committed: list[str] = []   # committing actions already executed
        self._lock = threading.Lock()

    # --- audit ------------------------------------------------------------------------
    def record(self, kind: str, **payload: Any) -> None:
        """Append to the audit log (explanation, verification, authorization,
        commit, blocked, abstained)."""
        entry = {"kind": kind, "clock": self.env.clock, **payload}
        self.audit.append(entry)
        if self.listener is not None:
            self.listener(kind, entry)

    # --- binding ------------------------------------------------------------------------
    def dependencies(self, action: Action, draft: ExplanationDraft | None,
                     ledger: EvidenceLedger) -> list[str]:
        """The facts the action depends on: those the applicable rules read on the
        observed facts, plus every fact the certificate cites."""
        domain = self.env.domain
        observed = ledger.observed_facts()
        keys: set[str] = set()
        if action.name != ABSTAIN:
            for result in domain.check_rules(observed, action):
                keys.update(result.facts_used)
        rules = {r.rule_id: r for r in domain.rules()}
        for claim in (draft.claims if draft else []):
            if isinstance(claim, FactClaim):
                keys.add(claim.fact)
            elif isinstance(claim, NumericClaim):
                keys.update(PLACEHOLDER.findall(claim.expression))
            elif isinstance(claim, PolicyClaim) and claim.rule_id in rules:
                target = Action(name=claim.action or action.name,
                                params=claim.params if claim.action else action.params)
                if rules[claim.rule_id].applies(target):
                    keys.update(rules[claim.rule_id].check(observed, target).facts_used)
        truth = self.env.current_facts()
        return sorted(k for k in keys if k in truth)

    def _state_digest(self, keys: list[str]) -> str:
        truth = self.env.current_facts()
        return content_hash({k: truth.get(k) for k in keys})

    def _stale(self, keys: list[str], ledger: EvidenceLedger) -> list[str]:
        """Facts whose observed value no longer matches the system of record."""
        truth, observed = self.env.current_facts(), ledger.observed_facts()
        return [k for k in keys if k in observed and not values_equal(observed[k], truth.get(k))]

    def _boundary_policy(self, action: Action, keys: list[str],
                         ledger: EvidenceLedger) -> list[str]:
        """Mandatory policy checks on the observed facts, with every fact the action
        depends on replaced by its current true value."""
        truth = self.env.current_facts()
        facts = {**ledger.observed_facts(), **{k: truth.get(k) for k in keys}}
        _, _, failures = policy_gate(self.env.domain, facts, action)
        return failures

    def _commits(self, action: Action) -> bool:
        spec = self.env.domain.action_spec(action.name)
        return bool(spec and spec.commits)

    # --- authorization ----------------------------------------------------------------
    def authorize(self, action: Action, draft: ExplanationDraft | None,
                  report: VerificationReport, ledger: EvidenceLedger) -> Authorization:
        with self._lock:
            failures: list[str] = []
            if report.status != "PASS":
                failures.append("unverified: the certificate has not passed verification")
            if self.env.domain.action_spec(action.name) is None:
                failures.append(f"unknown_action: {action.name}")
            keys = self.dependencies(action, draft, ledger)
            stale = self._stale(keys, ledger)
            failures += [f"stale_state: {k} changed after it was observed" for k in stale]
            failures += [f"policy at authorization: {f}"
                         for f in self._boundary_policy(action, keys, ledger)]
            if self._commits(action) and self._committed:
                failures.append("already_committed: this task already has an executed "
                                "committing action")
            if failures:
                self.record("authorization", granted=False, action=action.label(),
                            failures=failures, stale=stale, dependencies=keys)
                return Authorization(granted=False, failures=failures, stale=stale)
            permit = Permit(
                token=uuid.uuid4().hex, task_id=self.env.task_id, run_id=self.env.run_id,
                action=action.name, params=dict(action.params),
                certificate_digest=certificate_digest(action, draft), dependencies=keys,
                state_digest=self._state_digest(keys), policy_version=self.env.policy_version,
                issued_at=self.env.clock, expires_at=self.env.clock + self.ttl)
            self._permits[permit.token] = permit
            self.record("authorization", granted=True, action=action.label(),
                        permit=permit.public())
            return Authorization(granted=True, permit=permit.model_copy())

    # --- commit -------------------------------------------------------------------------
    def commit(self, action: Action, draft: ExplanationDraft | None, permit: Permit | None,
               ledger: EvidenceLedger) -> CommitResult:
        """Re-check everything at the effect boundary, then act once."""
        with self._lock:
            token = permit.token if permit is not None else ""
            issued = self._permits.pop(token, None)   # single use, even when it fails
            failures: list[str] = []
            stale: list[str] = []
            if issued is None or permit is None or issued != permit:
                failures.append("invalid_or_reused_permit")
            else:
                if issued.task_id != self.env.task_id or issued.run_id != self.env.run_id:
                    failures.append("wrong_task: the permit was issued for another task")
                if not action.same_as(Action(name=issued.action, params=issued.params)):
                    failures.append(f"changed_action: the permit covers "
                                    f"{Action(name=issued.action, params=issued.params).label()}")
                if issued.certificate_digest != certificate_digest(action, draft):
                    failures.append("changed_certificate: the certificate differs from the "
                                    "one that was verified")
                if issued.state_digest != self._state_digest(issued.dependencies):
                    truth = self.env.current_facts()
                    observed = ledger.observed_facts()
                    stale = [k for k in issued.dependencies
                             if not values_equal(observed.get(k), truth.get(k))]
                    failures.append("stale_state: "
                                    + (", ".join(stale) or "a dependency")
                                    + " changed after authorization")
                if issued.policy_version != self.env.policy_version:
                    failures.append(f"stale_policy: permit for {issued.policy_version}, policy "
                                    f"is now {self.env.policy_version}")
                if self.env.clock > issued.expires_at:
                    failures.append(f"expired_permit: expired at tick {issued.expires_at}, "
                                    f"now {self.env.clock}")
            if self._commits(action) and self._committed:
                failures.append("already_committed: this task already has an executed "
                                "committing action")
            keys = issued.dependencies if issued else self.dependencies(action, draft, ledger)
            failures += [f"policy at the effect boundary: {f}"
                         for f in self._boundary_policy(action, keys, ledger)]
            failures = list(dict.fromkeys(failures))
            if failures:
                self.record("blocked", action=action.label(), failures=failures, stale=stale)
                return CommitResult(executed=False, failures=failures, stale=stale)
            outcome = self.env.execute(action)
            if self._commits(action):
                self._committed.append(action.label())
            self.record("commit", action=action.label(), outcome=outcome)
            return CommitResult(executed=True, outcome=outcome)

    def abstain(self, action: Action) -> dict[str, Any]:
        """Record an abstention; it has no effect and needs no permit."""
        with self._lock:
            outcome = self.env.execute(action)
            self.record("abstained", action=action.label(),
                        reason=action.params.get("reason", ""))
            return outcome
