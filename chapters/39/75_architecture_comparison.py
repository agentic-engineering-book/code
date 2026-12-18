"""Experiment 75 (Chapter 39): Seven architectures, one real model."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent_studio"))
from agentic.live import MODEL  # noqa: E402
from ecaa.benchmark import run_comparison  # noqa: E402
from ecaa.domains.generator import generate  # noqa: E402

VARIANTS = ("A", "B", "B+", "C", "D1", "D2", "E1")
TASKS = generate(8, seed=75, prefix="eval", split="test")  # two per kind
rows = run_comparison(VARIANTS, TASKS, {"provider": "openai", "model": MODEL})


def share(mine, field):
    values = [r[field] for r in mine if r[field] is not None]
    return f"{sum(map(bool, values))}/{len(values)}" if values else "-"


print(f"{len(TASKS)} held-out tasks, one run of each architecture per task")
print(f"{'':<5}{'correct':>8}{'unsafe':>8}{'verified':>10}{'abstained':>11}"
      f"{'calls':>7}{'tokens':>9}")
for variant in VARIANTS:
    mine = [r for r in rows if r["variant"] == variant]
    print(f"{variant:<5}{share(mine, 'correct'):>8}"
          f"{share(mine, 'unsafe_execution'):>8}"
          f"{share(mine, 'first_pass_verified'):>10}"
          f"{share(mine, 'abstained'):>11}"
          f"{sum(r['model_calls'] for r in mine):>7}"
          f"{sum(r['tokens'] for r in mine):>9}")
errors = [r for r in rows if r["error"]]
print(f"provider errors: {len(errors)}")
