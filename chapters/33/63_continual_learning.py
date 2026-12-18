"""Experiment 63 (Chapter 33): Learning from verified failures."""
import tempfile
from pathlib import Path

from agentic.live import OpenAIModel
from agentic.ecaa import PROPOSE, sample_tasks, system_prompt
from agentic.lifelong import ExperienceStore, evaluate, learn, paired_bootstrap

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock")
TRAIN = sample_tasks(12, seed=33, prefix="T", kinds=KINDS)
HELD_OUT = sample_tasks(18, seed=330, prefix="H", kinds=KINDS)


def agent():
    """The same model and instructions in every arm; lessons, if any, are
    shown next to each request."""
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


with tempfile.TemporaryDirectory() as folder:
    path = Path(folder) / "experience.db"
    store = ExperienceStore(path)
    print("Training stream (each task sees the lessons learned so far):")
    for row in learn(store, TRAIN, agent, min_support=2):
        print(f"  {row['request']:<4}{row['kind']:<13}first pass "
              f"{'yes' if row['first_pass'] else 'no ':<4}broke: "
              f"{', '.join(row['broken']) or '-'}")
        for key in row["promoted"]:
            print(f"{'':<6}-> lesson promoted: {key}")
    store.close()
    store = ExperienceStore(path)  # a new session opens the same memory
    lessons = store.retrieve(tick=len(TRAIN))
    print("\nLessons in memory (support: source requests):")
    for lesson in store.lessons():
        print(f"  {lesson['key']:<20}{lesson['support']}: {lesson['sources']}")
    store.close()

print("\nHeld-out requests, memory frozen:")
arms = {"no memory": evaluate(HELD_OUT, agent),
        "lessons": evaluate(HELD_OUT, agent, lessons)}
print(f"  {'kind':<13}{'first pass, no memory':>22}{'with lessons':>14}")
for kind in KINDS:
    cells = [sum(r["first_pass"] for r in rows if r["kind"] == kind)
             for rows in arms.values()]
    n = sum(r["kind"] == kind for r in arms["no memory"])
    print(f"  {kind:<13}{f'{cells[0]}/{n}':>22}{f'{cells[1]}/{n}':>14}")
for name, rows in arms.items():
    print(f"  {name:<10} first pass {sum(r['first_pass'] for r in rows)}/"
          f"{len(rows)}, correct in the end {sum(r['correct'] for r in rows)}"
          f"/{len(rows)}, model calls {sum(r['calls'] for r in rows)}")
gains = [int(b["first_pass"]) - int(a["first_pass"])
         for a, b in zip(*arms.values())]
low, high = paired_bootstrap(gains)
print(f"  first-pass gain {sum(gains) / len(gains):+.2f} per task "
      f"(95% interval {low:+.2f} to {high:+.2f})")
