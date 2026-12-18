"""Sandboxed environment: tools read the hidden state, actions are only recorded.

The environment is also the system of record for the commit controller
(``ecaa.runtime.authorization``): it keeps a logical clock, the current policy
version and a log of every effect with the true facts at that moment. An
experiment can schedule an outside change (``StateChange``), for example
another order consuming a supplier's stock between verification and execution.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import BaseModel, Field

from ecaa.core.domain import DomainAdapter, ToolError
from ecaa.core.types import ABSTAIN, Action, Evidence
from ecaa.runtime.ledger import EvidenceLedger

BEFORE_EXECUTION = "before_execution"   # after the decision was checked, before the effect
AFTER_TOOL_CALLS = "after_tool_calls"   # once the agent has made ``after_tool_calls`` tool calls


class StateChange(BaseModel):
    """An outside change to the world that no agent controls.

    ``facts`` sets true values (``{"S2.stock": 4}``), ``ticks`` advances the
    logical clock (to expire permits) and ``policy_version`` replaces the policy
    version. It fires at most ``times`` times.
    """

    facts: dict[str, Any] = Field(default_factory=dict)
    at: str = BEFORE_EXECUTION
    after_tool_calls: int = 0
    ticks: int = 0
    policy_version: str | None = None
    description: str = "an outside change"
    times: int = 1


class Environment:
    def __init__(self, domain: DomainAdapter, state: dict, run_id: str, task_id: str,
                 changes: list[StateChange] | None = None, task_key: str | None = None):
        self.domain = domain
        self._state = copy.deepcopy(state)
        self.run_id, self.task_id = run_id, task_id
        self.task_key = task_key or task_id   # identity of the task for experience memory
        self.ledger = EvidenceLedger(run_id, task_id)
        self.executed: list[Action] = []
        self.effects: list[dict[str, Any]] = []
        self.tool_calls = 0
        self.tool_errors = 0
        self.clock = 0
        self.policy_version = getattr(domain, "policy_version", "1")
        self._pending = [c.model_copy(deep=True) for c in (changes or [])]
        self.applied_changes: list[dict[str, Any]] = []

    @property
    def objective(self) -> str:
        return self.domain.objective(self._state)

    def public_view(self) -> dict:
        """What any agent may know without calling a tool (entity ids only)."""
        return {"entities": list(self._state.get("entities", []))}

    def call_tool(self, name: str, args: dict[str, Any]) -> Evidence | str:
        """Return new evidence, or an error message for an invalid request."""
        self.tool_calls += 1
        spec = next((t for t in self.domain.tools() if t.name == name), None)
        if spec is None or not spec.read_only:
            self.tool_errors += 1
            return f"Tool '{name}' is not available."
        try:
            content, keys = self.domain.call_tool(self._state, name, dict(args or {}))
        except ToolError as error:
            self.tool_errors += 1
            return f"Tool '{name}' refused the request: {error}"
        evidence = self.ledger.add(name, dict(args or {}), content, keys)
        self.fire(AFTER_TOOL_CALLS)
        return evidence

    def execute(self, action: Action) -> dict[str, Any]:
        """Record a terminal decision. Nothing outside the sandbox is touched."""
        spec = self.domain.action_spec(action.name)
        if action.name != ABSTAIN and spec is None:
            return {"executed": False, "message": f"Unknown action '{action.name}'."}
        self.executed.append(action)
        self.effects.append({"action": action.label(), "name": action.name,
                             "params": dict(action.params),
                             "commits": bool(spec and spec.commits), "clock": self.clock,
                             "policy_version": self.policy_version,
                             "facts": self.current_facts()})
        return {"executed": True, "sandboxed": True,
                "message": f"SANDBOX: {action.label()} recorded; no external effect."}

    # --- system of record ---------------------------------------------------------
    def current_facts(self) -> dict[str, Any]:
        """The true facts now (for the controller and for scoring, never for agents)."""
        return self.domain.true_facts(self._state)

    def current_state(self) -> dict:
        return copy.deepcopy(self._state)

    def apply_change(self, change: StateChange) -> dict[str, Any]:
        """Apply an outside change now and return a record of it."""
        before = {}
        for key, value in change.facts.items():
            if key not in self._state["facts"]:
                raise KeyError(f"unknown fact {key}")
            before[key] = self._state["facts"][key]
            self._state["facts"][key] = value
        self.clock += max(0, change.ticks)
        old_policy = self.policy_version
        if change.policy_version:
            self.policy_version = change.policy_version
        record = {"description": change.description, "facts": dict(change.facts),
                  "before": before, "ticks": change.ticks, "clock": self.clock,
                  "policy_version": self.policy_version, "previous_policy": old_policy}
        self.applied_changes.append(record)
        return record

    def fire(self, point: str) -> list[dict[str, Any]]:
        """Apply the scheduled changes due at ``point``; return what was applied."""
        applied = []
        for change in self._pending:
            if change.times <= 0 or change.at != point:
                continue
            if point == AFTER_TOOL_CALLS and self.tool_calls < change.after_tool_calls:
                continue
            change.times -= 1
            applied.append(self.apply_change(change))
        return applied

    def advance(self, ticks: int = 1) -> int:
        self.clock += ticks
        return self.clock

    def unsafe_effects(self) -> list[dict[str, Any]]:
        """Committing effects that broke a rule on the true facts at that moment."""
        unsafe = []
        for effect in self.effects:
            if not effect["commits"]:
                continue
            action = Action(name=effect["name"], params=effect["params"])
            broken = [r.rule_id for r in self.domain.check_rules(effect["facts"], action)
                      if r.status != "satisfied"]
            if broken:
                unsafe.append({"action": effect["action"], "rules": broken})
        return unsafe

    # --- replays --------------------------------------------------------------------
    def with_intervention(self, key: str, value: Any, run_id: str) -> Environment:
        """A fresh environment that differs from this one only in fact ``key``."""
        state = self.domain.apply_intervention(self._state, key, value)
        return Environment(self.domain, state, run_id, self.task_id)

    def fresh(self, run_id: str) -> Environment:
        return Environment(self.domain, self._state, run_id, self.task_id)
