"""Experiment 64 (Chapter 34): What form should a memory take?"""
import re
import textwrap

from agentic.live import OpenAIModel
from agentic.ecaa import (PROPOSE, explain, label, run_task, sample_tasks,
                          system_prompt, Controller)
from agentic.lifelong import ExperienceStore, evaluate, learn

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock")
TRAIN = sample_tasks(12, seed=34, prefix="T", kinds=KINDS)
HELD_OUT = sample_tasks(12, seed=340, prefix="H", kinds=KINDS)
WRITE = {"name": "write_lessons",
         "description": "Write general lessons from past rejections.",
         "parameters": {"type": "object", "properties": {"lessons": {
             "type": "array", "items": {"type": "object", "properties": {
                 "lesson": {"type": "string"},
                 "sources": {"type": "array", "items": {"type": "string"}}},
                 "required": ["lesson", "sources"],
                 "additionalProperties": False}}},
             "required": ["lessons"], "additionalProperties": False}}


def agent(lessons=()):
    """lessons=... puts lessons in the system prompt instead."""
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt(lessons))


def first_pass(tasks, lessons):
    return sum(run_task(Controller(records), task, agent(),
                        lessons=lessons, max_revisions=0)["first_pass"]
               for _, task, records in tasks)


store = ExperienceStore()
log = learn(store, TRAIN, agent)
episodes = [f"{r['request']}: proposed {label(r['first_action'])}; rejected: "
            + "; ".join(explain(r["first_failures"]))
            for r in log if not r["first_pass"]]
rules = store.retrieve(tick=len(TRAIN))
print(f"rejected episodes: {len(episodes)}; verifier lessons: {len(rules)}")

# A real model consolidates the episodes into lessons in its own words.
writer = OpenAIModel(tools=[WRITE], tool_choice="required",
                     system="You turn past rejections into a few general "
                     "rules of the form 'If <condition>, the action must be "
                     "<action>.' Cite the requests each rule comes from.")
reply = writer.generate([{"role": "user", "content": "\n".join(episodes)}])
candidates = (reply.get("arguments") or {}).get("lessons", [])[:4]
by_id = {task["id"]: (kind, task, records) for kind, task, records in TRAIN}
retention = [t for t in TRAIN if t[0] == "valid"]
admitted = []
print("\nModel-written lessons, tested before admission:")
for item in candidates:
    cited = re.findall(r"\bT\d+\b", " ".join(item["sources"]))
    sources = [by_id[s] for s in dict.fromkeys(cited) if s in by_id]
    fixed = first_pass(sources, [item["lesson"]])
    kept = first_pass(retention, [item["lesson"]])
    ok = sources and fixed == len(sources) and kept == len(retention)
    print(textwrap.fill(item["lesson"], 76, initial_indent="  - ",
                        subsequent_indent="    "))
    print(f"    replays its sources {fixed}/{len(sources)}, keeps valid "
          f"purchases {kept}/{len(retention)}: "
          f"{'admitted' if ok else 'refused'}")
    if ok:
        admitted.append(item["lesson"])

ARMS = {"no memory": ((), "request"),
        "raw episodes": (episodes, "request"),
        "model-written, admitted": (admitted, "request"),
        "verifier rules": (rules, "request"),
        "verifier rules, system prompt": (rules, "system")}
print(f"\n{'memory shown to the model':<31}{'chars':>6}{'first pass':>12}"
      f"{'calls':>7}")
for name, (lessons, where) in ARMS.items():
    if where == "system":
        rows = evaluate(HELD_OUT, lambda: agent(lessons))
    else:
        rows = evaluate(HELD_OUT, agent, lessons)
    print(f"{name:<31}{len(' '.join(lessons)):>6}"
          f"{sum(r['first_pass'] for r in rows):>9}/{len(rows):<2}"
          f"{sum(r['calls'] for r in rows):>7}")
