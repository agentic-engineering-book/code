"""Experiment 66 (Chapter 35): A procedure the model writes, tested first."""
import textwrap

from agentic.live import OpenAIModel
from agentic.ecaa import POLICY, PROPOSE, sample_tasks, system_prompt
from agentic.lifelong import (STEPS, ExperienceStore, SkillRegistry, evaluate,
                              learn)

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock")
TRAIN = sample_tasks(12, seed=36, prefix="T", kinds=KINDS)
HELD_OUT = sample_tasks(12, seed=360, prefix="H", kinds=KINDS)
WRITE = {"name": "write_skill",
         "description": "Write a checking procedure to run before proposing.",
         "parameters": {"type": "object", "properties": {
             "name": {"type": "string"},
             "steps": {"type": "array",
                       "items": {"type": "string", "enum": list(STEPS)}}},
             "required": ["name", "steps"], "additionalProperties": False}}


def agent():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


# 1. Experience without memory: which rules did first attempts break?
store = ExperienceStore()
log = learn(store, TRAIN, agent, min_support=99)  # record, never promote
broken = sorted({f for row in log for f in row["broken"]})
print(textwrap.fill("rules broken in training: " + ", ".join(broken), 78,
                    subsequent_indent="  "))

# 2. A real model writes a procedure from that experience.
steps = "\n".join(f"- {name}: {fn.__doc__ or fn.__name__}"
                  for name, fn in STEPS.items())
writer = OpenAIModel(tools=[WRITE], tool_choice="required",
                     system="You write short checking procedures for a "
                     "procurement agent, using only the steps listed.")
reply = writer.generate([{"role": "user", "content":
                          f"Steps:\n{steps}\nRules broken in past tasks: "
                          f"{', '.join(broken)}. Write one procedure that "
                          "would have caught them."}])
skill = dict(reply.get("arguments") or {}, version=1,
             policy=POLICY["version"])
print(textwrap.fill(f"model's procedure {skill.get('name')!r}: "
                    + ", ".join(skill.get("steps", [])), 78,
                    subsequent_indent="  "))

# 3. Admission: allowed steps, policy, version, coverage, no side effects.
registry = SkillRegistry()
fixtures = [(task, {r["id"]: r for r in records})
            for _, task, records in TRAIN]
reasons = registry.admit(skill, fixtures, must_cover=broken)
print("admission:", "; ".join(reasons) or "admitted")

# 4. Held-out requests with and without the procedure's findings.
kind, task, records = HELD_OUT[0]
print(f"\nfindings for {task['id']} ({kind}):")
for line in registry.findings(task, {r["id"]: r for r in records}):
    print(textwrap.fill(line, 78, initial_indent="  ",
                        subsequent_indent="    "))
print()
for name, checks in (("no skill", None), ("admitted skill",
                                           registry.findings)):
    rows = evaluate(HELD_OUT, agent, checks=checks if not reasons else None)
    print(f"{name:<16} first pass {sum(r['first_pass'] for r in rows)}/"
          f"{len(rows)}, correct {sum(r['correct'] for r in rows)}/"
          f"{len(rows)}, model calls {sum(r['calls'] for r in rows)}")
