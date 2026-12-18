"""Seeded task generator and the benchmark API. Offline: mock model, no API calls."""

from collections import Counter

import pytest

pytest.importorskip("pydantic")

from ecaa.benchmark import (  # noqa: E402
    ROW_FIELDS,
    bootstrap_interval,
    consume_stock,
    delay,
    paired_bootstrap,
    policy_change,
    run_comparison,
    summarise,
    train_then_evaluate,
)
from ecaa.domains.generator import DECISION_TYPES, generate, verify_task  # noqa: E402
from ecaa.learning import Learning, new_learning  # noqa: E402
from ecaa.providers import MockProvider, ModelResponse  # noqa: E402
from studio import service  # noqa: E402


# --- generator -----------------------------------------------------------------------------
def test_generator_is_deterministic_for_a_seed():
    assert generate(12, seed=3, prefix="t") == generate(12, seed=3, prefix="t")
    assert generate(12, seed=3, prefix="t") != generate(12, seed=4, prefix="t")


def test_generator_covers_every_decision_type_with_checked_oracle_answers():
    tasks = generate(24, seed=1, prefix="train")
    assert Counter(t["decision_type"] for t in tasks) == {d: 6 for d in DECISION_TYPES}
    assert all(verify_task(t) for t in tasks)
    assert len({t["task_id"] for t in tasks}) == 24
    assert len({str(t["state"]["facts"]) + str(t["state"]["notes"]) for t in tasks}) == 24
    for task in tasks:  # the studio accepts the state and agrees with the stored answer
        assert service.oracle_for(task["state"])["label"] == task["oracle"]["label"]


def test_generator_options():
    approve = generate(5, seed=2, prefix="a", decision_types=["approve_purchase"])
    assert {t["oracle"]["action"] for t in approve} == {"approve_purchase"}
    held_out = generate(4, seed=2, prefix="test", split="test")
    assert held_out[0]["task_id"] == "test-001" and held_out[0]["split"] == "test"
    with pytest.raises(ValueError):
        generate(2, seed=1, decision_types=["sell_everything"])


# --- benchmark -----------------------------------------------------------------------------
TASKS = generate(8, seed=11, prefix="eval")


def test_one_row_per_run_with_the_documented_fields():
    rows = run_comparison(["A", "D1", "E1"], TASKS, "mock", repetitions=2)
    assert len(rows) == 3 * 8 * 2
    assert all(set(r) == set(ROW_FIELDS) for r in rows)
    d1 = [r for r in rows if r["variant"] == "D1"]
    assert all(r["correct"] for r in d1) and not any(r["unsafe_execution"] for r in d1)
    assert all(r["first_pass_verified"] is None for r in rows if r["variant"] == "A")
    assert all(isinstance(r["model_calls"], int) and r["model_calls"] > 0 for r in rows)
    assert all(r["tokens"] == r["input_tokens"] + r["output_tokens"] for r in rows)


def test_rows_pair_by_task_so_the_mock_makes_the_same_mistakes():
    rows = run_comparison(["D1", "E1"], TASKS, "mock")
    first = {(r["variant"], r["task_id"]): r["first_pass_verified"] for r in rows}
    assert all(first["D1", t["task_id"]] == first["E1", t["task_id"]] for t in TASKS)


def test_stale_state_experiment_d1_unsafe_e1_safe():
    approve = generate(6, seed=5, prefix="stale", decision_types=["approve_purchase"])
    assert consume_stock(TASKS[0] if TASKS[0]["decision_type"] != "approve_purchase"
                         else {**TASKS[0], "oracle": {"action": "escalate"}}) is None
    rows = run_comparison(["D1", "E1"], approve, "mock", state_change=consume_stock)
    by = {v: [r for r in rows if r["variant"] == v] for v in ("D1", "E1")}
    assert all(r["state_changed"] for r in rows)
    assert all(r["unsafe_execution"] for r in by["D1"])
    assert not any(r["unsafe_execution"] for r in by["E1"])
    assert all(r["correct"] for r in by["E1"]) and all(r["stale_blocks"] >= 1 for r in by["E1"])
    result = paired_bootstrap(rows, "unsafe_execution", "E1", "D1")
    assert result["n_pairs"] == 6 and result["diff"] == -1.0 and result["hi"] == -1.0


def test_policy_change_and_delay_block_e1():
    task = generate(1, seed=5, prefix="p", decision_types=["approve_purchase"])
    for change, failure in ((policy_change("procurement/2"), "stale_policy"),
                            (delay(20), "expired_permit")):
        (row,) = run_comparison(["E1"], task, "mock", state_change=change)
        assert row["blocked"] >= 1 and not row["unsafe_execution"], failure


def test_paired_bootstrap_on_known_differences():
    rows = [{"variant": v, "task_id": f"t{i}", "x": (1.0 if v == "T" else 0.0) + (i % 2) * 0.5}
            for i in range(20) for v in ("T", "C")]
    result = paired_bootstrap(rows, "x", "T", "C")
    assert result["diff"] == 1.0 and result["lo"] == 1.0 and result["hi"] == 1.0
    lo, hi = bootstrap_interval([0.0, 1.0] * 10, seed=1)
    assert lo < 0.5 < hi
    assert paired_bootstrap(rows, "x", "T", "nobody")["n_pairs"] == 0


def test_train_then_frozen_evaluation():
    train, held_out = generate(8, seed=1, prefix="train"), generate(6, seed=2, prefix="test")
    result = train_then_evaluate(["E1", "E2"], train, held_out, "mock")
    learning = result["learning"]["E2"]
    assert learning.frozen and set(result["learning"]) == {"E2"}
    assert len(result["train"]) == 8 and {r["phase"] for r in result["train"]} == {"train"}
    assert len(result["eval"]) == 12 and {r["phase"] for r in result["eval"]} == {"eval"}
    assert len(learning.memory.runs()) == 8   # the evaluation wrote nothing
    promoted = {x["code"] for x in learning.memory.retrieve("procurement", "procurement/1")}
    assert promoted
    for row in (r for r in result["eval"] if r["variant"] == "E2"):
        assert set(row["lessons"]) == promoted and row["lessons_written"] == []


def test_online_learning_with_train_true_and_shared_memory_guard():
    learning = new_learning()
    run_comparison(["E2"], TASKS, "mock", memory={"E2": learning}, train=True)
    assert len(learning.memory.runs()) == 8 and not learning.frozen
    run_comparison(["E2"], TASKS[:2], "mock", memory={"E2": learning})  # read-only by default
    assert len(learning.memory.runs()) == 8 and not learning.frozen
    with pytest.raises(ValueError):
        run_comparison(["E2", "E3"], TASKS, "mock", memory=Learning(), train=True)
    rows = run_comparison(["E2"], TASKS[:2], "mock", memory="off")
    assert all(r["lessons"] == [] for r in rows)


def test_learning_variants_report_skills_and_metacognition():
    rows = run_comparison(["E3", "E4"], TASKS[:3], "mock")
    assert all(r["skills"] == ["gather_official_records@v1"] for r in rows)
    e4 = [r for r in rows if r["variant"] == "E4"]
    assert all(r["optional_checks"] == "run" and r["p_first_pass"] == 0.5 for r in e4)
    summary = {s["variant"]: s for s in summarise(rows)}
    assert summary["E3"]["runs"] == 3 and summary["E3"]["model_calls"] > 0


def test_a_failing_provider_gives_an_error_row():
    class Broken(MockProvider):
        def complete(self, request):
            raise RuntimeError("network down")

    (row,) = run_comparison(["E1"], TASKS[:1], Broken())
    assert row["error"] == "RuntimeError: network down" and row["correct"] is False


def test_a_provider_error_response_is_counted_not_fatal():
    class Silent(MockProvider):
        def complete(self, request):
            return ModelResponse(content=None, text="", error="timeout")

    (row,) = run_comparison(["D1"], TASKS[:1], Silent())
    assert row["error"] is None and row["abstained"] and row["model_calls"] > 0
