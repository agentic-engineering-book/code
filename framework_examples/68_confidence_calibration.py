"""Experiment 68: Stated confidence and measured reliability, LangChain.

See framework_examples/README.
"""
import copy

from agentic.ecaa import PROPOSE, Controller, sample_tasks
from agentic.lifelong import Calibration, brier, group_of
from framework_examples.governed import LangChainModel, handle, index

KINDS = ("valid", "over_limit", "email_stock", "no_inventory")
TRAIN = sample_tasks(4, seed=68, prefix="T", kinds=KINDS)
TEST = sample_tasks(4, seed=680, prefix="H", kinds=KINDS)
# The propose tool with one more argument: the model's own confidence.
CONFIDENT = copy.deepcopy(PROPOSE)
CONFIDENT["parameters"]["properties"]["confidence"] = {
    "type": "number", "description": "probability from 0 to 1 that this "
    "proposal passes the company's verification"}
CONFIDENT["parameters"]["required"].append("confidence")
TOOL = {"type": "function", "function": CONFIDENT}


def first(task, listed):
    """One proposal, checked once: (stated confidence, passed)."""
    result = handle(Controller(listed), task, LangChainModel(tool=TOOL),
                    max_revisions=0)
    stated = result["attempts"][0]["certificate"].get("confidence", 0.5)
    return float(stated), result["first_pass"]


def run():
    calibration, overall = Calibration(), Calibration()
    for _, task, listed in TRAIN:
        _, passed = first(task, listed)
        calibration.update(group_of(task, index(listed)), passed)
        overall.update("all", passed)
    lines = [f"{'test':<5}{'group':<15}{'stated':>7}{'learned':>9}"
             f"{'passed':>8}"]
    stated, learned, one = [], [], []
    for _, task, listed in TEST:
        group = group_of(task, index(listed))
        confidence, passed = first(task, listed)
        stated.append((confidence, passed))
        learned.append((calibration.predict(group), passed))
        one.append((overall.predict("all"), passed))
        lines.append(f"{task['id']:<5}{group:<15}{confidence:>7.2f}"
                     f"{calibration.predict(group):>9.2f}{int(passed):>8}")
    lines.append("Brier score (lower is better):")
    lines.append(f"  stated {brier(stated):.3f}, learned per group "
                 f"{brier(learned):.3f}, one rate for all {brier(one):.3f}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
