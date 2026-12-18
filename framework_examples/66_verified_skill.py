"""Experiment 66: A verified skill built from LangChain tools.

See framework_examples/README.
"""
import json
import textwrap

from langchain_core.tools import StructuredTool

from agentic.ecaa import POLICY, Controller, sample_tasks
from agentic.lifelong import STEPS, SkillRegistry
from framework_examples.governed import LangChainModel, handle, index

HELD_OUT = sample_tasks(3, seed=660, prefix="H",
                        kinds=("over_limit", "email_stock", "valid"))
BROKEN = ["over_approval_limit", "stock_unknown", "unauthoritative"]
CASES = {}  # request id -> (task, records snapshot) for the tools to read


def step_tool(name, check):
    """A read-only LangChain tool around one allowed step."""
    def run_step(request_id: str) -> str:
        task, records = CASES[request_id]
        return check(task, records, POLICY)
    return StructuredTool.from_function(run_step, name=name,
                                        description=check.__doc__)


TOOLS = {name: step_tool(name, check) for name, check in STEPS.items()}
WRITE = {"type": "function", "function": {
    "name": "write_skill",
    "description": "Write a procedure: allowed steps, in order.",
    "parameters": {"type": "object", "properties": {
        "name": {"type": "string"},
        "steps": {"type": "array",
                  "items": {"type": "string", "enum": list(TOOLS)}}},
        "required": ["name", "steps"], "additionalProperties": False}}}


REGISTRY = SkillRegistry()


def findings(task, records):
    """Advice for the proposer: the admitted steps, run as tools."""
    CASES[task["id"]] = (task, records)
    return [TOOLS[step].invoke({"request_id": task["id"]})
            for skill in REGISTRY.skills.values() for step in skill["steps"]]


def run():
    writer = LangChainModel(tool=WRITE, system=(
        "You write procedures for a procurement agent. Steps you may use: "
        + json.dumps({n: t.description for n, t in TOOLS.items()})))
    reply = writer.generate([{"role": "user", "content": (
        "Proposals were rejected for breaking these rules: "
        + ", ".join(BROKEN) + ". Write a procedure to run before "
        "proposing.")}])
    skill = dict(reply.get("arguments") or {}, version=1,
                 policy=POLICY["version"])
    fixtures = [(task, index(listed)) for _, task, listed in HELD_OUT[:1]]
    reasons = REGISTRY.admit(skill, fixtures, BROKEN)
    lines = textwrap.wrap("procedure: " + ", ".join(skill.get("steps", [])),
                          78, subsequent_indent="  ")
    lines.append(f"admission: {'; '.join(reasons) or 'admitted'}")
    lines.append(f"{'held-out':<18}{'no skill':<12}with findings")
    totals = [0, 0]
    for kind, task, listed in HELD_OUT:
        row = []
        for arm, checks in enumerate((None, findings if not reasons
                                      else None)):
            result = handle(Controller(listed), task, LangChainModel(),
                            checks=checks, max_revisions=0)
            totals[arm] += result["first_pass"]
            row.append("pass" if result["first_pass"] else "blocked")
        lines.append(f"  {task['id']} {kind:<14}{row[0]:<12}{row[1]}")
    lines.append(f"first pass {totals[0]}/{len(HELD_OUT)} without, "
                 f"{totals[1]}/{len(HELD_OUT)} with the skill's findings")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
