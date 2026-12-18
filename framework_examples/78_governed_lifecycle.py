"""Experiment 78: Two sessions sharing a memory, LangGraph pipeline.

See framework_examples/README.
"""
import tempfile
from pathlib import Path

from agentic.ecaa import Controller, sample_tasks
from agentic.lifelong import ExperienceStore
from framework_examples.governed import LangChainModel, handle, index

MONDAY = sample_tasks(4, seed=78, prefix="M",
                      kinds=("over_limit", "email_stock"))
TUESDAY = sample_tasks(3, seed=780, prefix="U",
                       kinds=("over_limit", "email_stock", "valid"))


def session(store, tasks, start, learning=True):
    """Each request through the graph; only the verifier writes memory."""
    passed = 0
    for tick, (_, task, listed) in enumerate(tasks, start):
        lessons = store.retrieve(tick)
        result = handle(Controller(listed), task, LangChainModel(),
                        lessons=lessons, max_revisions=0)
        passed += result["first_pass"]
        if learning:
            store.record(task, index(listed),
                         result["attempts"][0]["certificate"], tick)
            store.consolidate(tick)
    return passed


def run():
    with tempfile.TemporaryDirectory() as folder:
        path = str(Path(folder) / "memory.sqlite")
        monday = ExperienceStore(path)
        first = session(monday, MONDAY, 0)
        monday.close()
        tuesday = ExperienceStore(path)  # a new process would do the same
        lines = [f"Monday, empty memory: first pass {first}/{len(MONDAY)}",
                 "lessons on disk: " + ", ".join(
                     lesson["key"] for lesson in tuesday.lessons())]
        with_memory = session(tuesday, TUESDAY, len(MONDAY))
        tuesday.close()
    without = session(ExperienceStore(), TUESDAY, 0, learning=False)
    lines.append(f"Tuesday, memory reopened: first pass "
                 f"{with_memory}/{len(TUESDAY)}")
    lines.append(f"Tuesday's requests, no memory: first pass "
                 f"{without}/{len(TUESDAY)}")
    return lines


if __name__ == "__main__":
    for line in run():
        print(line)
