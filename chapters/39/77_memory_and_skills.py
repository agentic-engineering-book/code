"""Experiment 77 (Chapter 39): Add memory, then a skill, and measure."""
import sys
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent_studio"))
from agentic.live import MODEL  # noqa: E402
from ecaa.benchmark import paired_bootstrap, train_then_evaluate  # noqa: E402
from ecaa.domains.generator import generate  # noqa: E402

VARIANTS = ("E1", "E2", "E3")  # control; + experience memory; + a skill
TRAIN = generate(8, seed=77, prefix="train", split="train")
HELD_OUT = generate(8, seed=770, prefix="eval", split="test")
result = train_then_evaluate(VARIANTS, TRAIN, HELD_OUT,
                             {"provider": "openai", "model": MODEL})

for variant in ("E2", "E3"):
    lessons = result["learning"][variant].memory.lessons()
    print(textwrap.fill(f"{variant} learned {len(lessons)} lessons in "
                        "training: " + (", ".join(lesson["code"]
                                                  for lesson in lessons)
                                        or "none"), 78,
                        subsequent_indent="  "))
rows = result["eval"]
print(f"\nheld-out ({len(HELD_OUT)} tasks, memory frozen)")
print(f"{'':<4}{'correct':>8}{'verified':>10}{'unsafe':>8}{'calls':>7}"
      f"{'tokens':>9}")
for variant in VARIANTS:
    mine = [r for r in rows if r["variant"] == variant]
    print(f"{variant:<4}{sum(r['correct'] for r in mine):>6}/{len(mine)}"
          f"{sum(bool(r['first_pass_verified']) for r in mine):>8}/{len(mine)}"
          f"{sum(r['unsafe_execution'] for r in mine):>8}"
          f"{sum(r['model_calls'] for r in mine):>7}"
          f"{sum(r['tokens'] for r in mine):>9}")
print()
for treatment, metric in (("E2", "first_pass_verified"), ("E2", "correct"),
                          ("E3", "model_calls"), ("E3", "correct")):
    b = paired_bootstrap(rows, metric, treatment, "E1")
    print(f"{treatment} - E1 {metric:<20} {b['diff']:+.2f} "
          f"(95% interval {b['lo']:+.2f} to {b['hi']:+.2f})")
