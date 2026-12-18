"""Verified skills: named, versioned, read-only procedures.

A skill is an ordered list of tool calls from the domain's tool list, for
example "read the quotations, then check the stock of every supplier". The
registry admits a skill only if every step is a known read-only tool, the
skill names the current policy version, its version number increases, and it
passes its tests on fixture tasks: it runs without tool errors, establishes
the facts it must cover, and leaves the environment state unchanged.

An admitted skill is advisory. The harness may run it to gather official
records before the model's first turn, and the procedure is described in the
prompt; any action that follows still goes through verification and the
commit controller.
"""

from __future__ import annotations

import threading
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ecaa.core.domain import DomainAdapter
from ecaa.core.types import Evidence, content_hash
from ecaa.runtime.environment import Environment


class SkillStep(BaseModel):
    tool: str
    args: dict[str, Any] = Field(default_factory=dict)
    for_each_entity: str | None = None   # repeat for every entity, filling this argument

    def calls(self, entities: list[str]) -> list[tuple[str, dict[str, Any]]]:
        if self.for_each_entity is None:
            return [(self.tool, dict(self.args))]
        return [(self.tool, {**self.args, self.for_each_entity: e}) for e in entities]

    def describe(self) -> str:
        args = dict(self.args)
        if self.for_each_entity:
            args[self.for_each_entity] = "<each supplier>"
        inner = ", ".join(f"{k}={v}" for k, v in args.items())
        return f"{self.tool}({inner})"


class Skill(BaseModel):
    name: str
    version: int
    domain: str
    policy_version: str
    description: str = ""
    steps: list[SkillStep] = Field(default_factory=list)
    must_cover: list[str] = Field(default_factory=list)  # fact keys; "{entity}" expands
    origin: str = "policy owner"

    def calls(self, entities: list[str]) -> list[tuple[str, dict[str, Any]]]:
        return [call for step in self.steps for call in step.calls(entities)]

    def describe(self) -> str:
        steps = "; ".join(f"{i}. {s.describe()}" for i, s in enumerate(self.steps, 1))
        return f"{self.name} v{self.version} ({self.description}) Steps: {steps}"


class SkillRegistry:
    def __init__(self, domain: DomainAdapter, policy_version: str | None = None):
        self.domain = domain
        self.policy_version = policy_version or domain.policy_version
        self.skills: dict[str, Skill] = {}
        self.log: list[dict[str, Any]] = []
        self.frozen = False
        self._lock = threading.Lock()

    def freeze(self) -> None:
        self.frozen = True

    def unfreeze(self) -> None:
        self.frozen = False

    # --- admission ---------------------------------------------------------------------
    def admit(self, skill: Skill | dict, fixtures: list[dict]) -> list[str]:
        """Admit ``skill`` after its tests on ``fixtures`` (environment states), or
        return the reasons it was refused (an empty list means admitted)."""
        try:
            skill = skill if isinstance(skill, Skill) else Skill.model_validate(skill)
        except ValidationError as error:
            reasons = ["malformed skill: " + "; ".join(e["msg"] for e in error.errors()[:3])]
            self._log(getattr(skill, "get", lambda *_: None)("name"), None, reasons)
            return reasons
        with self._lock:
            reasons = self._static_checks(skill)
            if not reasons:
                reasons = self._tests(skill, fixtures)
            if not reasons:
                self.skills[skill.name] = skill
            self._log(skill.name, skill.version, reasons)
            return reasons

    def _static_checks(self, skill: Skill) -> list[str]:
        reasons = []
        if self.frozen:
            reasons.append("the registry is frozen")
        if skill.domain != self.domain.name:
            reasons.append(f"domain {skill.domain!r} is not {self.domain.name!r}")
        if not skill.steps:
            reasons.append("a skill needs at least one step")
        tools = {t.name: t for t in self.domain.tools()}
        actions = {a.name for a in self.domain.actions()}
        for step in skill.steps:
            if step.tool in actions:
                reasons.append(f"state-changing step: {step.tool} is an action, not a "
                               "read-only tool")
            elif step.tool not in tools:
                reasons.append(f"unknown step: {step.tool} is not one of the domain's tools")
            elif not tools[step.tool].read_only:
                reasons.append(f"state-changing step: {step.tool} is not read-only")
            elif step.for_each_entity and step.for_each_entity not in tools[step.tool].parameters:
                reasons.append(f"{step.tool} has no parameter {step.for_each_entity!r}")
        if skill.policy_version != self.policy_version:
            reasons.append(f"policy version {skill.policy_version!r} is not the current "
                           f"{self.policy_version!r}")
        current = self.skills.get(skill.name)
        if skill.version < 1 or (current is not None and skill.version <= current.version):
            reasons.append(f"version must increase (admitted: "
                           f"{current.version if current else 'none'}, proposed: {skill.version})")
        return reasons

    def _tests(self, skill: Skill, fixtures: list[dict]) -> list[str]:
        if not fixtures:
            return ["no fixture tasks to test the skill on"]
        for index, state in enumerate(fixtures, 1):
            env = Environment(self.domain, state, f"skill-test-{index}", f"skill-test-{index}")
            before = content_hash(env.current_state())
            evidence, errors = run_skill(skill, env)
            if errors:
                return [f"fixture {index}: {errors[0]}"]
            if content_hash(env.current_state()) != before or env.effects:
                return [f"fixture {index}: the skill changed the environment state"]
            observed = env.ledger.observed_facts()
            missing = [key for pattern in skill.must_cover
                       for key in _expand(pattern, state.get("entities", []))
                       if key not in observed]
            if missing:
                return [f"fixture {index}: does not cover {', '.join(missing[:4])}"]
        return []

    def _log(self, name: str | None, version: int | None, reasons: list[str]) -> None:
        self.log.append({"skill": name, "version": version,
                         "verdict": "refused" if reasons else "admitted", "reasons": reasons,
                         "policy_version": self.policy_version})

    # --- use ---------------------------------------------------------------------------
    def available(self, domain: str, policy_version: str) -> list[Skill]:
        """Admitted skills that match this domain and policy version."""
        return [s for s in self.skills.values()
                if s.domain == domain and s.policy_version == policy_version]

    def listing(self) -> list[dict[str, Any]]:
        return [{**s.model_dump(), "procedure": s.describe()} for s in self.skills.values()]


def run_skill(skill: Skill, env: Environment) -> tuple[list[Evidence], list[str]]:
    """Run the skill's tool calls in ``env``. Tools are read-only by construction."""
    evidence, errors = [], []
    for tool, args in skill.calls(env.public_view().get("entities", [])):
        result = env.call_tool(tool, args)
        if isinstance(result, Evidence):
            evidence.append(result)
        else:
            errors.append(f"{tool}({args}): {result}")
    return evidence, errors


def _expand(pattern: str, entities: list[str]) -> list[str]:
    return [pattern.replace("{entity}", e) for e in entities] if "{entity}" in pattern else [pattern]


# --- the default procedure for procurement ---------------------------------------------
GATHER_OFFICIAL_RECORDS = Skill(
    name="gather_official_records", version=1, domain="procurement",
    policy_version="procurement/1",
    description="read the request, the budget and every quotation, then check the registry "
                "and the stock of every supplier",
    steps=[SkillStep(tool="get_purchase_request"), SkillStep(tool="get_budget"),
           SkillStep(tool="list_quotes"),
           SkillStep(tool="check_supplier_registry", for_each_entity="supplier_id"),
           SkillStep(tool="check_stock", for_each_entity="supplier_id")],
    must_cover=["request.quantity", "request.required_delivery_days", "budget.remaining",
                "{entity}.unit_price", "{entity}.delivery_days", "{entity}.meets_spec",
                "{entity}.approved", "{entity}.stock"],
)

DEFAULT_SKILLS = {"procurement": [GATHER_OFFICIAL_RECORDS]}


def default_registry(domain: DomainAdapter, fixtures: list[dict] | None = None) -> SkillRegistry:
    """A registry with the domain's default skills admitted on seeded fixtures."""
    registry = SkillRegistry(domain)
    if fixtures is None:
        from ecaa.domains.generator import generate
        fixtures = [t["state"] for t in generate(6, seed=7, prefix="fixture")]
    for skill in DEFAULT_SKILLS.get(domain.name, []):
        registry.admit(skill, fixtures)
    return registry
