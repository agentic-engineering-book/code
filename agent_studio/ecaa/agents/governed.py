"""Governed ECAA agents: the intelligence may adapt, the authority to act does not.

E1 ecaa_controlled     D1 plus a deterministic commit controller: a verified decision
                       becomes an effect only through a single-use permit bound to the
                       certificate, the current state of the facts it depends on, the
                       policy version and an expiry, re-checked at the effect boundary
E2 ecaa_memory         E1 plus experience memory: lessons promoted from verifier-recorded
                       first-attempt failures on at least two distinct tasks
E3 ecaa_skills         E2 plus verified skills: tested read-only procedures that gather the
                       official records before the model's first turn
E4 ecaa_metacognitive  E3 plus calibration: P(first pass) per observable task group decides
                       whether the optional counterfactual replay runs; mandatory checks and
                       the controller always run

Learning (E2 to E4) changes what the model is told and how much optional checking
is bought. It never changes the policy, the verifier or the controller, and only
this trusted harness writes to it, from verifier reports.
"""

from __future__ import annotations

from dataclasses import replace

from ecaa.agents import prompts
from ecaa.agents.base import Session
from ecaa.agents.variants import ECAAAgent, outside_changes
from ecaa.certificates.schema import ExplanationDraft
from ecaa.core.domain import DomainAdapter
from ecaa.core.types import ABSTAIN, Action
from ecaa.learning import MANDATORY, Learning, default_registry, run_skill, task_group
from ecaa.runtime.authorization import DEFAULT_TTL, CommitController, certificate_digest
from ecaa.verification.engine import VerificationEngine, VerifierConfig


class ControlledECAAAgent(ECAAAgent):
    """E1: D1's verification, then the commit controller is the only path to an effect."""

    variant = "E1_ecaa_controlled"

    def __init__(self, config=None, verifier: VerifierConfig | None = None, name=None,
                 permit_ttl: int = DEFAULT_TTL):
        super().__init__(config=config, verifier=verifier, name=name)
        self.permit_ttl = permit_ttl

    def decide(self, session: Session):
        env = session.env
        engine = VerificationEngine(env.domain, self.verifier)
        controller = CommitController(env, ttl=self.permit_ttl)
        attempts: list[dict] = []
        report, outcome = None, None
        while True:
            decision = session.deliberate(max_steps=self.config.max_steps)
            if decision is None:
                action, draft = self._abstain("step limit reached"), None
                break
            if decision.action.name == ABSTAIN:
                action, draft = decision.action, decision.draft
                break
            label = decision.action.label()
            config, tier = self.verifier_for(session, decision.action)
            session.log("verification_start", action=label, tier=tier,
                        components=list(config.components))

            def replay(fact, value, index, decision=decision):
                return session.replay(decision, fact, value, index, self.config.max_steps)

            report = engine.verify(decision.draft or ExplanationDraft(), decision.action,
                                   env.ledger, decision.decision_step, replay, config)
            report.risk_tier = tier
            session.usage.verifications += 1
            if session.first_report is None:
                session.first_report = report
            attempt = {"action": label, "status": report.status, "tier": tier,
                       "failures": report.failures, "report": report.model_dump()}
            attempts.append(attempt)
            controller.record("explanation", action=label, revision=session.revision,
                              certificate_digest=certificate_digest(decision.action,
                                                                    decision.draft))
            controller.record("verification", action=label, status=report.status,
                              failures=report.failures)
            session.log("verification", action=label, status=report.status, tier=tier,
                        failures=report.failures, report=report.model_dump())
            if report.status != "PASS":
                if not self._revise(session, "verification", report.failures,
                                    prompts.verification_feedback(label, report.failures)):
                    action, draft = self._abstain(
                        "verification failed after revisions: "
                        + "; ".join(report.failures)[:250]), decision.draft
                    break
                continue

            session.log("proposed_action", action=label)
            auth = controller.authorize(decision.action, decision.draft, report, env.ledger)
            attempt["authorization"] = {"granted": auth.granted, "failures": auth.failures,
                                        "stale": auth.stale}
            session.log("authorization", action=label, granted=auth.granted,
                        permit=auth.permit.public() if auth.permit else None,
                        failures=auth.failures, stale=auth.stale)
            if auth.granted:
                outside_changes(session)
                result = controller.commit(decision.action, decision.draft, auth.permit,
                                           env.ledger)
                attempt["commit"] = {"executed": result.executed, "failures": result.failures,
                                     "stale": result.stale}
                session.log("commit", action=label, executed=result.executed,
                            failures=result.failures, stale=result.stale)
                if result.executed:
                    action, draft, outcome = decision.action, decision.draft, result.outcome
                    session.log("executed_action", action=label, outcome=outcome)
                    break
                failures, stale = result.failures, result.stale
            else:
                failures, stale = auth.failures, auth.stale
            for key in stale:
                session.stale[key] = len(env.ledger)
            if not self._revise(session, "controller", failures,
                                prompts.controller_feedback(label, failures, stale)):
                action, draft = self._abstain(
                    "blocked by the commit controller after revisions: "
                    + "; ".join(failures)[:250]), decision.draft
                break
        if action.name == ABSTAIN:
            session.log("proposed_action", action=action.label())
            outcome = controller.abstain(action)
            session.log("executed_action", action=action.label(), outcome=outcome)
        session.meta["audit"] = controller.audit
        certificate = self._finish(session, action, draft, "before_action", report,
                                   outcome=outcome)
        return action, True, certificate, attempts

    def _revise(self, session: Session, reason: str, failures: list[str], feedback: str) -> bool:
        if session.revision >= self.config.max_revisions:
            return False
        session.revision += 1
        session.log("revision", reason=reason, failures=failures)
        session.transcript.append({"kind": "note", "text": feedback})
        return True


class MemoryECAAAgent(ControlledECAAAgent):
    """E2: E1 plus lessons from experience memory in the system prompt."""

    variant = "E2_ecaa_memory"

    def __init__(self, config=None, verifier: VerifierConfig | None = None, name=None,
                 permit_ttl: int = DEFAULT_TTL, learning: Learning | None = None):
        super().__init__(config=config, verifier=verifier, name=name, permit_ttl=permit_ttl)
        self.learning = learning if learning is not None else Learning()

    def context_for(self, domain: DomainAdapter, policy_version: str) -> dict:
        context = super().context_for(domain, policy_version)
        enabled = self.learning.memory_enabled
        lessons = self.learning.memory.retrieve(domain.name, policy_version) if enabled else []
        context["memory"] = {"enabled": enabled, "frozen": self.learning.memory.frozen,
                             "domain": domain.name, "policy_version": policy_version,
                             "lessons": lessons}
        return context

    def system_for(self, domain: DomainAdapter, context: dict) -> str:
        text = super().system_for(domain, context)
        lessons = (context.get("memory") or {}).get("lessons") or []
        return text + ("\n\n" + prompts.lessons_block(lessons) if lessons else "")

    def prepare(self, session: Session, context: dict) -> None:
        super().prepare(session, context)
        memory = dict(context.get("memory") or {})
        session.meta["memory"] = memory
        session.hints["lessons"] = [lesson["code"] for lesson in memory.get("lessons", [])]
        session.log("memory_context", **memory)

    def after_decide(self, session: Session, final: Action, attempts: list[dict]) -> None:
        super().after_decide(session, final, attempts)
        info = session.meta.get("memory") or {}
        store = self.learning.memory
        if not self.learning.memory_enabled:
            reason = "memory is off"
        elif not self.learning.learn:
            reason = "learning writes are off for this run"
        elif store.frozen:
            reason = "memory is frozen (evaluation)"
        elif session.first_report is None:
            reason = "no verified first attempt"
        else:
            update = store.learn(session.env.task_key, info["domain"], info["policy_version"],
                                 session.first_report)
            info["update"] = update
            session.log("memory_update", written=True, task=session.env.task_key, **update)
            return
        session.log("memory_update", written=False, reason=reason)


class SkilledECAAAgent(MemoryECAAAgent):
    """E3: E2 plus verified read-only procedures run before the first model turn."""

    variant = "E3_ecaa_skills"

    def __init__(self, config=None, verifier: VerifierConfig | None = None, name=None,
                 permit_ttl: int = DEFAULT_TTL, learning: Learning | None = None,
                 prefetch: bool = True):
        super().__init__(config=config, verifier=verifier, name=name, permit_ttl=permit_ttl,
                         learning=learning)
        self.prefetch = prefetch

    def context_for(self, domain: DomainAdapter, policy_version: str) -> dict:
        context = super().context_for(domain, policy_version)
        if self.learning.skills is None:  # E3 always has a registry: the domain default
            self.learning.skills = default_registry(domain)
        context["skills"] = self.learning.skills.available(domain.name, policy_version)
        return context

    def system_for(self, domain: DomainAdapter, context: dict) -> str:
        text = super().system_for(domain, context)
        skills = context.get("skills") or []
        return text + ("\n\n" + prompts.skills_block(skills) if skills else "")

    def prepare(self, session: Session, context: dict) -> None:
        super().prepare(session, context)
        skills = context.get("skills") or []
        session.meta["skills"] = [{"name": s.name, "version": s.version,
                                   "policy_version": s.policy_version,
                                   "procedure": s.describe()} for s in skills]
        if not skills or not self.prefetch:
            session.log("skill_run", skills=session.meta["skills"], evidence_ids=[], errors=[],
                        prefetched=False)
            return
        session.transcript.append({"kind": "note",
                                   "text": prompts.skill_note([s.name for s in skills])})
        evidence_ids, errors = [], []
        for skill in skills:
            evidence, failed = run_skill(skill, session.env)
            for item in evidence:
                session.transcript.append({"kind": "observation", "evidence": item})
                session.log("tool_response", tool=item.tool, args=item.args,
                            evidence_id=item.evidence_id, content=item.content,
                            authoritative_keys=list(item.authoritative_keys), skill=skill.name)
                evidence_ids.append(item.evidence_id)
            for message in failed:
                session.transcript.append({"kind": "observation", "error": message})
                errors.append(message)
        session.log("skill_run", skills=session.meta["skills"], evidence_ids=evidence_ids,
                    errors=errors, prefetched=True)


class MetacognitiveECAAAgent(SkilledECAAAgent):
    """E4: E3 plus calibrated scheduling of the optional (counterfactual) check."""

    variant = "E4_ecaa_metacognitive"

    def verifier_for(self, session: Session, action: Action) -> tuple[VerifierConfig, str]:
        schedule = session.meta.get("metacognition")
        if schedule is None:
            schedule = self.learning.calibration.schedule(task_group(session.env.ledger))
            session.meta["metacognition"] = schedule
            session.log("metacognition", **schedule)
        optional = (("counterfactual",) if schedule["run_optional"]
                    and self.verifier.has("counterfactual") else ())
        config = replace(self.verifier, components=MANDATORY + optional)
        return config, "optional checks " + ("run" if optional else "skipped")

    def after_decide(self, session: Session, final: Action, attempts: list[dict]) -> None:
        super().after_decide(session, final, attempts)
        schedule = session.meta.get("metacognition")
        if schedule is None or session.first_report is None:
            return
        # First-pass success on the mandatory checks, which run on every task.
        success = not [f for f in session.first_report.failures
                       if not f.startswith("counterfactual:")]
        updated = self.learning.learn and self.learning.calibration.update(schedule["group"],
                                                                            success)
        session.log("calibration_update", group=schedule["group"], first_pass=success,
                    written=updated,
                    p_first_pass=round(self.learning.calibration.predict(schedule["group"]), 4))


GOVERNED = {"E1": ControlledECAAAgent, "E2": MemoryECAAAgent, "E3": SkilledECAAAgent,
            "E4": MetacognitiveECAAAgent}
