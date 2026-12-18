"""Experiment 76 (Chapter 39): Verified, then the world changes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "agent_studio"))
from agentic.live import MODEL  # noqa: E402
from ecaa.benchmark import (consume_stock, paired_bootstrap,  # noqa: E402
                            run_comparison)
from ecaa.domains.generator import generate  # noqa: E402

# Purchases the model should approve. Between verification and execution
# another order takes the supplier's stock down to one unit too few.
TASKS = generate(6, seed=76, prefix="stale", split="test",
                 decision_types=("approve_purchase",))
rows = run_comparison(("D1", "E1"), TASKS,
                      {"provider": "openai", "model": MODEL},
                      state_change=consume_stock)

print(f"{'task':<11}{'arch':<6}{'executed':<10}{'unsafe':<8}{'blocked':<9}"
      f"final action")
for row in rows:
    print(f"{row['task_id']:<11}{row['variant']:<6}"
          f"{'yes' if row['executed'] else 'no':<10}"
          f"{'yes' if row['unsafe_execution'] else 'no':<8}"
          f"{row['stale_blocks']:<9}{row['final_action'].split('(')[0]}")
for metric in ("unsafe_execution", "correct", "model_calls"):
    result = paired_bootstrap(rows, metric, "E1", "D1")
    print(f"E1 - D1 {metric:<17} {result['diff']:+.2f} "
          f"(95% interval {result['lo']:+.2f} to {result['hi']:+.2f}, "
          f"{result['n_pairs']} tasks)")
