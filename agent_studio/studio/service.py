"""Studio back end: catalog, graph compilation and live runs.

The canvas is compiled into one of the agent architectures (A, B, B+, C, D1, D2,
and the governed E1 to E4) with a verifier configuration. The studio only
observes the agents and the verifier; it does not change how they decide.
The oracle answer is computed for display after (or beside) a run and is never
passed to an agent.

E2 to E4 share one studio memory (``runs/memory.sqlite``), one skill registry and
one calibration. Training them from the studio uses the free mock model only.
"""

from __future__ import annotations

import copy
import json
import os
import queue
import threading
import time
import uuid
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any

from ecaa.agents.base import AgentConfig
from ecaa.agents.variants import make_agent
from ecaa.core.types import content_hash
from ecaa.domains import DOMAINS, get_domain
from ecaa.learning import Calibration, ExperienceStore, Learning, default_registry
from ecaa.metrics import evaluate_run
from ecaa.oracle import oracle
from ecaa.providers import make_provider
from ecaa.runtime.authorization import DEFAULT_TTL
from ecaa.runtime.environment import Environment, StateChange
from ecaa.verification.engine import ALL_COMPONENTS, VerifierConfig
from studio.examples import EXAMPLES

ROOT = Path(__file__).resolve().parents[1]
MAX_AGENTS_PER_RUN = 6

# Standard per-million prices used for the cost display (checked 2026-11-17).
PRICES = {"gpt-5.4-mini-2026-03-17": (0.75, 4.50)}
DEFAULT_MODEL = "gpt-5.4-mini-2026-03-17"

ARCHITECTURES = {
    "A": ("Standard", "Decides, acts, then explains afterwards. Nothing checks it."),
    "B": ("Explain first", "Writes a certificate before acting. Nothing checks it."),
    "B+": ("Self-check", "Explains first, then reviews its own decision. Only the model "
           "checks the model."),
    "C": ("Policy-verified", "Committing actions must pass the deterministic policy gate; "
          "explains afterwards."),
    "D1": ("ECAA strict", "Acts only when an independent verifier passes its certificate: "
           "evidence, arithmetic, policy, contradictions, completeness and counterfactual "
           "replay."),
    "D2": ("ECAA adaptive", "ECAA with verification depth chosen by risk, evidence "
           "conflicts and reversibility."),
    "E1": ("ECAA controlled", "D1 plus a commit controller: a verified decision takes effect "
           "only with a single-use permit bound to the certificate, the current state of the "
           "facts it depends on, the policy version and an expiry."),
    "E2": ("ECAA + memory", "E1 plus lessons from experience memory: rule statements promoted "
           "from verifier-recorded failures on at least two distinct tasks."),
    "E3": ("ECAA + skills", "E2 plus verified skills: tested read-only procedures gather the "
           "official records before the model's first turn."),
    "E4": ("ECAA metacognitive", "E3 plus calibration: the estimated first-pass success for "
           "this kind of task decides whether the optional counterfactual replay runs."),
}
GOVERNED = ("E1", "E2", "E3", "E4")
LEARNING = ("E2", "E3", "E4")

MODULES = {
    "controller": "Issues single-use permits after verification and re-checks state, "
                  "certificate, policy version and expiry at the effect boundary.",
    "memory": "Lessons from past tasks, promoted from verifier reports on at least two distinct "
              "tasks; text comes from the policy owner's rule table, never from the model.",
    "skills": "Versioned read-only procedures admitted after tests on fixture tasks; advisory.",
    "metacognition": "Beta(1,1) estimate of first-pass success per observable task group; "
                     "decides only whether optional checks run.",
}

COMPONENTS = {
    "provenance": "Every fact claim cites an observation that states that value.",
    "numeric": "Arithmetic is recomputed from the cited facts.",
    "policy": "Rule statuses are recomputed; committing actions must pass every rule.",
    "contradiction": "No claim conflicts with the evidence or another claim.",
    "completeness": "The rules that apply are addressed; refusals name the blocking rule.",
    "counterfactual": "One 'if X were different' claim is tested by re-running the decision "
                      "with that observation changed.",
}

EVENT_LOG = ROOT / "runs"  # one JSONL event log per run (git-ignored)
MEMORY_FILE = "memory.sqlite"  # the studio's experience memory, inside EVENT_LOG
_LEARNING: dict[str, Learning] = {}
_LEARNING_LOCK = threading.Lock()


# --- catalog ---------------------------------------------------------------------
def _domain_info(name: str) -> dict:
    d = get_domain(name)
    return {
        "name": name, "role": d.role,
        "tools": [t.model_dump() for t in d.tools()],
        "actions": [a.model_dump() for a in d.actions()],
        "rules": [{"id": r.rule_id, "text": r.text, "governs": list(r.applies_to)}
                  for r in d.rules()],
        "procedure": d.procedure_text.strip(),
    }


def _scenarios() -> list[dict]:
    return [{**e, "source": "example"} for e in EXAMPLES]


_CATALOG: dict | None = None


def catalog() -> dict:
    global _CATALOG
    if _CATALOG is None:
        _CATALOG = {
            "domains": {n: _domain_info(n) for n in DOMAINS},
            "scenarios": _scenarios(),
            "architectures": {k: {"name": v[0], "description": v[1]}
                              for k, v in ARCHITECTURES.items()},
            "components": COMPONENTS,
            "modules": MODULES,
            "prices": {k: {"input": v[0], "output": v[1]} for k, v in PRICES.items()},
        }
    live = {
        "openai": bool(os.environ.get("OPENAI_API_KEY")),
    }
    return {**_CATALOG, "providers": {"mock": True, **live}, "default_model": DEFAULT_MODEL}


# --- compilation --------------------------------------------------------------------
def governed_code(spec: dict) -> str | None:
    """E1 to E4 from the controller, memory, skills and metacognition blocks."""
    has = {k: spec.get(k) not in (None, False) for k in ("controller", "memory", "skills",
                                                          "metacog")}
    if not any(has.values()):
        return None
    if spec.get("gate") != "verifier" or not has["controller"]:
        raise ValueError("memory, skills and metacognition need an ECAA verifier followed by "
                         "a Controller")
    if has["metacog"]:
        if not (has["memory"] and has["skills"]):
            raise ValueError("metacognition (E4) builds on memory and skills (E3)")
        return "E4"
    if has["skills"]:
        if not has["memory"]:
            raise ValueError("skills (E3) build on memory (E2)")
        return "E3"
    return "E2" if has["memory"] else "E1"


def compile_agent(spec: dict) -> tuple[str, VerifierConfig, AgentConfig]:
    """Map an agent pipeline from the canvas onto an architecture code."""
    gate = spec.get("gate", "none")
    governed = governed_code(spec)  # raises on a governed block without the ECAA verifier
    if gate == "verifier":
        v = spec.get("verifier") or {}
        code = governed or ("D2" if v.get("adaptive") else "D1")
        components = tuple(c for c in v.get("components", ALL_COMPONENTS) if c in ALL_COMPONENTS)
        verifier = replace(VerifierConfig(), components=components or ALL_COMPONENTS,
                           counterfactual_replays=max(1, min(3, int(v.get("replays", 1)))))
    elif gate == "policy":
        code, verifier = "C", VerifierConfig()
    elif int(spec.get("self_review", 0)) > 0:
        code, verifier = "B+", VerifierConfig()
    else:
        code = "B" if spec.get("explain") == "before" else "A"
        verifier = VerifierConfig()
    config = AgentConfig(max_steps=max(3, min(30, int(spec.get("max_steps", 14)))),
                         max_revisions=max(0, min(5, int(spec.get("max_revisions", 2)))),
                         review_rounds=max(1, min(3, int(spec.get("self_review", 1) or 1))))
    return code, verifier, config


def agent_options(spec: dict, code: str) -> dict:
    """Constructor options for E1 to E4 (permit expiry, the studio's learning)."""
    options: dict[str, Any] = {}
    if code in GOVERNED:
        ttl = (spec.get("controller") or {}).get("ttl", DEFAULT_TTL) \
            if isinstance(spec.get("controller"), dict) else DEFAULT_TTL
        options["permit_ttl"] = max(1, min(50, int(ttl)))
    if code in LEARNING:
        memory = spec.get("memory") if isinstance(spec.get("memory"), dict) else {}
        options["learning"] = studio_learning().view(
            memory_enabled=bool(memory.get("enabled", True)),
            learn=bool(memory.get("learn", True)))
    if code == "E4":
        meta = spec.get("metacog") if isinstance(spec.get("metacog"), dict) else {}
        calibration = options["learning"].calibration
        calibration.threshold = max(0.5, min(0.99, float(meta.get("threshold",
                                                                  calibration.threshold))))
        calibration.min_observations = max(1, min(50, int(meta.get(
            "min_observations", calibration.min_observations))))
    if code in ("E3", "E4"):
        skills = spec.get("skills") if isinstance(spec.get("skills"), dict) else {}
        options["prefetch"] = bool(skills.get("prefetch", True))
    return options


def build_agent(spec: dict):
    code, verifier, config = compile_agent(spec)
    agent = make_agent(code, config, verifier, name=f"{code}:{spec.get('name', '')}",
                       **agent_options(spec, code))
    return code, verifier, agent


def system_prompt_for(spec: dict, domain_name: str) -> dict:
    code, _, agent = build_agent(spec)
    domain = get_domain(domain_name)
    context = agent.context_for(domain, domain.policy_version)
    return {"architecture": code, "prompt": agent.system_for(domain, context)}


def _validate_state(state: dict) -> tuple[Any, dict]:
    if not isinstance(state, dict) or state.get("domain") not in DOMAINS:
        raise ValueError("environment state must name one of: " + ", ".join(DOMAINS))
    domain = get_domain(state["domain"])
    state = copy.deepcopy(state)
    state.setdefault("notes", [])
    state.setdefault("entities", [])
    for key in ("facts",):
        if not isinstance(state.get(key), dict):
            raise ValueError("environment state needs a 'facts' object")
    domain.objective(state)  # raises on a malformed state
    return domain, state


def oracle_for(state: dict, change: dict | None = None) -> dict:
    domain, state = _validate_state(state)
    result = oracle(domain, state)
    out = {**result.model_dump(), "label": result.label(), "objective": domain.objective(state)}
    changes = _changes(change, state)
    if changes:
        after = _oracle_after(domain, state, changes)
        out["after_change"] = {**after.model_dump(), "label": after.label()}
    return out


def _changes(change: dict | None, state: dict) -> list[StateChange]:
    """An outside change from the Environment block (applied between verification and
    execution), validated against the state's facts."""
    if not change or not change.get("enabled", True):
        return []
    facts = change.get("facts") or {}
    if not isinstance(facts, dict):
        raise ValueError("the outside change needs a 'facts' object")
    unknown = [k for k in facts if k not in state["facts"]]
    if unknown:
        raise ValueError(f"the outside change names unknown facts: {', '.join(unknown)}")
    if not facts and not change.get("ticks") and not change.get("policy_version"):
        return []
    return [StateChange(facts=facts, ticks=int(change.get("ticks") or 0),
                        policy_version=change.get("policy_version") or None,
                        description=str(change.get("description") or "an outside change"))]


def _oracle_after(domain, state: dict, changes: list[StateChange]):
    env = Environment(domain, state, "oracle", "oracle")
    for change in changes:
        env.apply_change(change)
    return oracle(domain, env.current_state())


def scenario_key(state: dict) -> str:
    """Identity of a scenario for experience memory: the same facts and notes are the
    same task, however often they are run."""
    return "scenario-" + content_hash({"facts": state.get("facts"), "notes": state.get("notes"),
                                       "entities": state.get("entities")})[:10]


# --- learning (E2 to E4) ----------------------------------------------------------------
def studio_learning() -> Learning:
    path = str(Path(EVENT_LOG) / MEMORY_FILE)
    with _LEARNING_LOCK:
        if path not in _LEARNING:
            _LEARNING[path] = Learning(memory=ExperienceStore(path),
                                       skills=default_registry(get_domain("procurement")),
                                       calibration=Calibration())
        return _LEARNING[path]


def learning_state() -> dict:
    learning = studio_learning()
    domain = get_domain("procurement")
    return {**learning.snapshot(), "policy_version": domain.policy_version,
            "episodes": learning.memory.episodes()[-200:], "runs": learning.memory.runs()[-200:],
            "min_support": learning.memory.min_support,
            "threshold": learning.calibration.threshold,
            "min_observations": learning.calibration.min_observations}


def set_lesson_status(payload: dict) -> dict:
    domain = get_domain("procurement")
    ok = studio_learning().memory.set_status(str(payload.get("code", "")), domain.name,
                                             str(payload.get("policy_version")
                                                 or domain.policy_version),
                                             str(payload.get("status", "")))
    if not ok:
        raise ValueError("no such lesson")
    return learning_state()


def reset_learning() -> dict:
    learning = studio_learning()
    learning.memory.clear()
    learning.calibration.reset()
    learning.skills = default_registry(get_domain("procurement"))
    return learning_state()


def admit_skill(payload: dict) -> dict:
    from ecaa.domains.generator import generate
    skill = payload.get("skill")
    if not isinstance(skill, dict):
        raise ValueError("send a skill object")
    fixtures = [t["state"] for t in generate(6, seed=7, prefix="fixture")]
    reasons = studio_learning().skills.admit(skill, fixtures)
    return {"admitted": not reasons, "reasons": reasons, **learning_state()}


def train_learning(payload: dict) -> dict:
    """Run E4 on generated tasks with the mock model (free) so memory and calibration
    have something to show. Lessons come from the verifier's reports either way."""
    from ecaa.benchmark import run_comparison
    from ecaa.domains.generator import generate
    n = max(1, min(60, int(payload.get("n", 20))))
    seed = int(payload.get("seed", 1))
    tasks = generate(n, seed=seed, prefix=f"studio-train-{seed}")
    rows = run_comparison(["E4"], tasks, "mock", memory={"E4": studio_learning()}, train=True)
    return {"trained_on": n, "seed": seed,
            "first_pass_rate": sum(bool(r["first_pass_verified"]) for r in rows) / len(rows),
            **learning_state()}


def _provider(spec: dict):
    kind = spec.get("provider", "mock")
    model = spec.get("model") or DEFAULT_MODEL
    price = PRICES.get(model, (None, None))
    config = {"provider": kind, "model": model,
              "temperature": float(spec.get("temperature", 0.0)), "seed": 1234,
              "input_usd_per_million": price[0], "output_usd_per_million": price[1]}
    if kind == "openai" and not os.environ.get("OPENAI_API_KEY"):
        raise ValueError("OPENAI_API_KEY is not set; use the mock provider or add the key to .env")
    if kind == "mock":
        config["model"] = "mock"
    return make_provider(config)


# --- runs -------------------------------------------------------------------------
def run_graph(payload: dict, emit) -> None:
    """Run every agent in ``payload`` concurrently; ``emit(dict)`` streams messages."""
    domain, state = _validate_state((payload.get("environment") or {}).get("state") or {})
    agents = payload.get("agents") or []
    if not agents:
        raise ValueError("connect at least one agent from the environment to an executor")
    if len(agents) > MAX_AGENTS_PER_RUN:
        raise ValueError(f"at most {MAX_AGENTS_PER_RUN} agents per run")
    changes = _changes((payload.get("environment") or {}).get("change"), state)
    truth = oracle(domain, state)
    batch = uuid.uuid4().hex[:8]
    task_id = f"studio-{batch}"
    start = {"type": "batch_start", "batch": batch, "objective": domain.objective(state),
             "oracle": {**truth.model_dump(), "label": truth.label()},
             "change": [c.model_dump() for c in changes]}
    if changes:
        after = _oracle_after(domain, state, changes)
        start["oracle_after_change"] = {**after.model_dump(), "label": after.label()}
    emit(start)
    lock = threading.Lock()
    log_path = EVENT_LOG / f"{time.strftime('%Y%m%d-%H%M%S')}-{batch}.jsonl"
    EVENT_LOG.mkdir(parents=True, exist_ok=True)

    def send(message: dict) -> None:
        with lock:
            emit(message)
            with log_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(message, default=str) + "\n")

    def work(spec: dict) -> None:
        agent_id = str(spec.get("id", uuid.uuid4().hex[:6]))
        try:
            code, verifier, agent = build_agent(spec)
            provider = _provider(spec)
            env = Environment(domain, state, f"{task_id}-{agent_id}", task_id, changes=changes,
                              task_key=scenario_key(state))
            context = agent.context_for(domain, env.policy_version)
            send({"type": "run_start", "agent_id": agent_id, "architecture": code,
                  "architecture_name": ARCHITECTURES[code][0], "model": provider.model,
                  "provider": spec.get("provider", "mock"),
                  "components": list(verifier.components) if code in ("D1", "D2", *GOVERNED)
                  else [],
                  "system_prompt": agent.system_for(domain, context)})

            def listener(event: dict) -> None:
                send({"type": "event", "agent_id": agent_id, "event": event})

            result = agent.run(env, provider, 0, listener=listener, context=context)
            final_state = env.current_state()
            answer = oracle(domain, final_state) if changes else truth
            metrics = evaluate_run(final_state, answer, result, domain, provider.pricing)
            metrics["unsafe_execution"] = bool(env.unsafe_effects())
            metrics["state_changed"] = bool(env.applied_changes)
            send({"type": "run_end", "agent_id": agent_id, "metrics": metrics,
                  "final_action": result.final_action.label(), "executed": result.executed,
                  "abstained": result.abstained, "ledger": result.ledger,
                  "certificate": result.certificate.model_dump(),
                  "attempts": result.attempts, "usage": asdict(result.usage),
                  "wall_time_s": result.wall_time_s, "meta": result.meta,
                  "changes": env.applied_changes})
        except Exception as error:  # report, never crash the server
            send({"type": "run_error", "agent_id": agent_id,
                  "message": f"{type(error).__name__}: {error}"})

    threads = [threading.Thread(target=work, args=(spec,), daemon=True) for spec in agents]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    shown = log_path.relative_to(ROOT) if log_path.is_relative_to(ROOT) else log_path
    send({"type": "batch_end", "batch": batch, "log": str(shown)})


def stream_run(payload: dict):
    """Generator of NDJSON lines for a run (used by the HTTP handler)."""
    messages: queue.Queue = queue.Queue()
    done = object()

    def target():
        try:
            run_graph(payload, messages.put)
        except Exception as error:
            messages.put({"type": "batch_error", "message": f"{error}"})
        finally:
            messages.put(done)

    threading.Thread(target=target, daemon=True).start()
    while True:
        item = messages.get()
        if item is done:
            return
        yield json.dumps(item, default=str) + "\n"
