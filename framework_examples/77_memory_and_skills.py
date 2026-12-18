"""Experiment 77: Memory and skills in one LangGraph pipeline.

See framework_examples/README.
"""
from agentic.ecaa import POLICY, Controller, rule, sample_tasks
from agentic.lifelong import SkillRegistry
from framework_examples.governed import LangChainModel, handle, index

HELD_OUT = sample_tasks(3, seed=77, prefix="H",
                        kinds=("over_limit", "email_stock", "stale_quote"))
LESSONS = [rule(key) for key in ("over_approval_limit", "stock_unknown")]
SKILL = {"name": "pre_check", "version": 1, "policy": POLICY["version"],
         "steps": ["compute_total", "check_approval_limit",
                   "check_quote_age", "check_stock_source",
                   "list_required_facts"]}


def run():
    registry = SkillRegistry()
    fixtures = [(task, index(listed)) for _, task, listed in HELD_OUT]
    reasons = registry.admit(SKILL, fixtures, ("over_approval_limit",
                                               "stale_quote"))
    arms = {"model only": ((), None),
            "lessons": (LESSONS, None),
            "lessons and skill": (LESSONS, registry.findings)}
    lines = [f"skill admission: {'; '.join(reasons) or 'admitted'}",
             f"{'first pass':<20}" + "".join(
                 f"{task['id'] + ' ' + kind:<17}"
                 for kind, task, _ in HELD_OUT).rstrip()]
    for name, (lessons, checks) in arms.items():
        cells = []
        for _, task, listed in HELD_OUT:
            result = handle(Controller(listed), task, LangChainModel(),
                            lessons=lessons, checks=checks, max_revisions=0)
            cells.append("pass" if result["first_pass"] else "blocked")
        lines.append((f"{name:<20}" + "".join(f"{c:<17}" for c in cells))
                     .rstrip())
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
