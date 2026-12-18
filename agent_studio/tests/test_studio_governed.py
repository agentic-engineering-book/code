"""Agent Studio back end for the governed architectures (E1 to E4): compilation,
outside changes, learning endpoints and the static front end. Mock model only."""

import json
from pathlib import Path

import pytest

pytest.importorskip("pydantic")

from studio import service  # noqa: E402
from studio.examples import MONITORS  # noqa: E402

STATIC = Path(service.__file__).resolve().parent / "static"
VERIFIED = {"gate": "verifier", "verifier": {}}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "EVENT_LOG", tmp_path)
    yield


@pytest.mark.parametrize(("blocks", "code"), [
    ({"controller": {}}, "E1"),
    ({"controller": {}, "memory": {}}, "E2"),
    ({"controller": {}, "memory": {}, "skills": {}}, "E3"),
    ({"controller": {}, "memory": {}, "skills": {}, "metacog": {}}, "E4"),
])
def test_governed_pipelines_compile(blocks, code):
    assert service.compile_agent({**VERIFIED, **blocks})[0] == code


@pytest.mark.parametrize("blocks", [
    {"memory": {}},                                          # no controller
    {"controller": {}, "skills": {}},                        # skills without memory
    {"controller": {}, "memory": {}, "metacog": {}},         # metacognition without skills
])
def test_invalid_governed_pipelines_are_rejected(blocks):
    with pytest.raises(ValueError):
        service.compile_agent({**VERIFIED, **blocks})
    with pytest.raises(ValueError):
        service.compile_agent({"gate": "policy", "controller": {}})


def test_options_reach_the_agent():
    _, _, agent = service.build_agent({**VERIFIED, "controller": {"ttl": 9}, "memory": {
        "enabled": False, "learn": False}, "skills": {"prefetch": False}, "metacog": {}})
    assert agent.permit_ttl == 9 and agent.prefetch is False
    assert agent.learning.memory_enabled is False and agent.learning.learn is False
    assert agent.learning.memory is service.studio_learning().memory


def run(payload):
    return [json.loads(x) for x in service.stream_run(payload)]


def test_outside_change_scenario_d1_versus_e1():
    lines = run({"environment": {"state": MONITORS, "change": {
        "enabled": True, "facts": {"S2.stock": 4}, "description": "another order"}},
        "agents": [{"id": "d1", "provider": "mock", **VERIFIED},
                   {"id": "e1", "provider": "mock", **VERIFIED, "controller": {"ttl": 5}}]})
    start = lines[0]
    assert start["oracle"]["label"] == "approve_purchase(supplier_id=S2)"
    assert start["oracle_after_change"]["label"] == "reject_all_quotes"
    ends = {m["agent_id"]: m for m in lines if m["type"] == "run_end"}
    assert ends["d1"]["metrics"]["unsafe_execution"] and not ends["d1"]["metrics"]["correct"]
    assert not ends["e1"]["metrics"]["unsafe_execution"] and ends["e1"]["metrics"]["correct"]
    assert [a["kind"] for a in ends["e1"]["meta"]["audit"]].count("blocked") == 1
    events = [m["event"]["event"] for m in lines if m["type"] == "event" and m["agent_id"] == "e1"]
    for expected in ("authorization", "state_change", "commit", "revision"):
        assert expected in events


def test_disabled_or_invalid_change():
    assert "after_change" not in service.oracle_for(MONITORS, {"enabled": False,
                                                               "facts": {"S2.stock": 4}})
    with pytest.raises(ValueError):
        service.oracle_for(MONITORS, {"facts": {"S9.stock": 1}})


def test_memory_learns_once_per_scenario_and_shows_provenance():
    spec = {"id": "e2", "provider": "mock", **VERIFIED, "controller": {}, "memory": {
        "enabled": True, "learn": True}}
    for _ in range(2):
        lines = run({"environment": {"state": MONITORS}, "agents": [spec]})
        assert not [m for m in lines if m["type"] in ("run_error", "batch_error")]
    state = service.learning_state()
    assert [r["task"] for r in state["runs"]] == [service.scenario_key(MONITORS)] * 2
    assert len({e["task"] for e in state["episodes"]}) <= 1   # one distinct task
    assert state["lessons"] == []                              # so no lesson yet
    (end,) = [m for m in lines if m["type"] == "run_end"]
    assert end["meta"]["memory"]["enabled"] is True


def test_learning_endpoints():
    trained = service.train_learning({"n": 6, "seed": 2})
    assert trained["trained_on"] == 6 and len(trained["runs"]) == 6
    assert trained["calibration"] and trained["skills"][0]["name"] == "gather_official_records"
    lessons = trained["lessons"]
    assert lessons and all(len(x["sources"]) >= 2 for x in lessons)
    code = lessons[0]["code"]
    state = service.set_lesson_status({"code": code, "status": "quarantined"})
    assert next(x for x in state["lessons"] if x["code"] == code)["status"] == "quarantined"
    prompt = service.system_prompt_for({**VERIFIED, "controller": {}, "memory": {}},
                                       "procurement")["prompt"]
    assert next(x for x in state["lessons"] if x["code"] == code)["text"] not in prompt
    with pytest.raises(ValueError):
        service.set_lesson_status({"code": "nope", "status": "active"})
    refused = service.admit_skill({"skill": {
        "name": "buy_first", "version": 1, "domain": "procurement",
        "policy_version": "procurement/1", "steps": [{"tool": "approve_purchase"}]}})
    assert not refused["admitted"] and "state-changing" in refused["reasons"][0]
    admitted = service.admit_skill({"skill": {
        "name": "quotes_then_stock", "version": 1, "domain": "procurement",
        "policy_version": "procurement/1",
        "steps": [{"tool": "list_quotes"}, {"tool": "check_stock",
                                            "for_each_entity": "supplier_id"}]}})
    assert admitted["admitted"] and len(admitted["skills"]) == 2
    reset = service.reset_learning()
    assert reset["lessons"] == [] and reset["calibration"] == [] and len(reset["skills"]) == 1


def test_catalog_lists_the_governed_architectures():
    catalog = service.catalog()
    for code in ("E1", "E2", "E3", "E4"):
        assert code in catalog["architectures"]
    assert set(catalog["modules"]) == {"controller", "memory", "skills", "metacognition"}


def test_front_end_has_the_new_blocks_templates_and_tab():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    for template in ('value="example"', 'value="compare"', 'value="all"', 'value="blank"',
                     'value="stale"', 'value="governed"', 'value="memory"'):
        assert template in html
    assert 'data-tab="governed"' in html
    for block in ("controller:", "memory:", "skills:", "metacog:"):
        assert block in script
