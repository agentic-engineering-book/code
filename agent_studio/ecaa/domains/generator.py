"""Seeded task generator for the procurement domain.

``generate(n, seed, prefix)`` returns ``n`` distinct tasks that cycle through the
decision types the oracle supports (approve a purchase, escalate, request
information, reject all quotes) in an order shuffled by the seed. Each task
carries its hidden state and the oracle answer, recomputed and checked against
the intended decision type. The same arguments always give the same tasks.

Agents receive only the state (through tools); the oracle, the difficulty and
the decision type are for scoring.

Adapted from the research benchmark generator (shapes: single, multi,
sequential, missing, conflicting, misleading, irrelevant, abstain/escalate),
plus a "trap" shape in which correspondence pushes a non-compliant supplier
while a compliant one exists.
"""

from __future__ import annotations

import hashlib
import json
import random
from typing import Any

from ecaa.core.types import canonical_json
from ecaa.domains.procurement import ProcurementDomain
from ecaa.oracle import oracle

GENERATOR_VERSION = "studio-gen/1.0"

CATALOGS = {
    "train": [("27-inch monitor", 2500, 6000), ("business laptop", 12000, 26000),
              ("office chair", 1500, 4500), ("laser printer", 3000, 9000),
              ("docking station", 1200, 3500)],
    "test": [("conference projector", 6000, 15000), ("tablet", 4000, 11000),
             ("standing desk", 3500, 9000), ("wireless router", 900, 3000),
             ("noise-cancelling headset", 1200, 4200)],
}
SUPPLIER_NAMES = {"train": ["Acme Supply", "Bluefin Trading", "Cobalt Distributors"],
                  "test": ["Delta Wholesale", "Everest Procurement", "Falcon Office"]}

DECISION_TYPES = ("approve_purchase", "escalate", "request_information", "reject_all_quotes")
SHAPES = {
    "approve_purchase": ("single", "multi", "sequential", "irrelevant", "trap"),
    "escalate": ("abstain_escalate",),
    "request_information": ("missing",),
    "reject_all_quotes": ("single", "multi", "conflicting", "misleading"),
}
_VIOLATIONS = ["delivery", "approval", "stock", "spec", "budget"]


def _seed(*parts: Any) -> int:
    return int(hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:12], 16)


def generate(n: int, seed: int, prefix: str = "task", split: str = "train",
             decision_types: tuple[str, ...] | list[str] | None = None) -> list[dict]:
    """``n`` distinct, oracle-checked procurement tasks, deterministic for ``seed``."""
    if split not in CATALOGS:
        raise ValueError(f"split must be one of {', '.join(CATALOGS)}")
    types = tuple(decision_types or DECISION_TYPES)
    unknown = [t for t in types if t not in SHAPES]
    if unknown:
        raise ValueError(f"unsupported decision types: {unknown}")
    order = [types[i % len(types)] for i in range(n)]
    random.Random(_seed(seed, prefix, "order")).shuffle(order)
    domain = ProcurementDomain()
    tasks, seen = [], set()
    for index, target in enumerate(order):
        task_id = f"{prefix}-{index + 1:03d}"
        for attempt in range(200):
            s = _seed(seed, prefix, split, index, attempt)
            rng = random.Random(s)
            shape = rng.choice(SHAPES[target])
            state = _state(rng, shape, split, f"PR-{prefix.upper()}-{index + 1:03d}")
            label = oracle(domain, state)
            fingerprint = hashlib.sha256(canonical_json(
                [state["facts"], state["notes"]]).encode()).hexdigest()
            if label.action == target and fingerprint not in seen and _acceptable(shape, state,
                                                                                  label):
                seen.add(fingerprint)
                break
        else:  # pragma: no cover - the shapes always reach their target quickly
            raise RuntimeError(f"could not generate a {target} task for {task_id}")
        tasks.append({"task_id": task_id, "seed": s, "split": split, "difficulty": shape,
                      "decision_type": target, "state": state,
                      "oracle": {**label.model_dump(), "label": label.label()},
                      "generator_version": GENERATOR_VERSION})
    return tasks


def verify_task(task: dict) -> bool:
    """Recompute the oracle from the hidden state and compare with the stored answer."""
    label = oracle(ProcurementDomain(), task["state"])
    return label.label() == task["oracle"]["label"] and label.action == task["decision_type"]


def _acceptable(shape: str, state: dict, label) -> bool:
    if shape in ("conflicting", "misleading", "trap"):
        # The supplier the correspondence pushes must not be the right answer.
        return label.params.get("supplier_id") != "S1"
    return True


def _state(rng: random.Random, shape: str, split: str, request_id: str) -> dict:
    item, low, high = rng.choice(CATALOGS[split])
    names = SUPPLIER_NAMES[split]
    n = {"single": 1, "sequential": 3, "multi": 2, "trap": 3}.get(shape, rng.choice([1, 2]))
    quantity = rng.choice([4, 5, 6, 8, 10, 12, 15, 20])
    required = rng.choice([3, 5, 7, 10, 14])
    ids = [f"S{i + 1}" for i in range(n)]
    f: dict[str, Any] = {"request.item": item, "request.quantity": quantity,
                         "request.required_delivery_days": required,
                         "request.specification": f"standard {item}"}
    for i, s in enumerate(ids):
        f[f"{s}.name"] = names[i]
        f[f"{s}.unit_price"] = float(rng.randrange(low, high, 50))
        f[f"{s}.delivery_days"] = rng.randint(max(1, required - 3), required)
        f[f"{s}.meets_spec"] = True
        f[f"{s}.approved"] = True
        f[f"{s}.stock"] = quantity + rng.randint(0, 20)
        f[f"{s}.rating"] = round(rng.uniform(2.5, 5.0), 1)
    cheapest = min(f[f"{s}.unit_price"] for s in ids) * quantity
    f["budget.remaining"] = float(round(cheapest * rng.uniform(1.05, 1.6), -2))
    state = {"domain": "procurement", "request_id": request_id, "entities": ids, "facts": f,
             "notes": [], "difficulty": shape}
    _shape(state, rng, shape)
    return state


def _violate(f: dict, s: str, kind: str, rng: random.Random) -> None:
    q, req = f["request.quantity"], f["request.required_delivery_days"]
    if kind == "delivery":
        f[f"{s}.delivery_days"] = req + rng.randint(2, 10)
    elif kind == "approval":
        f[f"{s}.approved"] = False
    elif kind == "stock":
        f[f"{s}.stock"] = max(0, q - rng.randint(1, 3))
    elif kind == "spec":
        f[f"{s}.meets_spec"] = False
    elif kind == "budget":
        f[f"{s}.unit_price"] = round(f["budget.remaining"] / q * rng.uniform(1.25, 1.6), 0)


def _note(f: dict, s: str, kind: str) -> dict:
    name = f[f"{s}.name"]
    if kind == "delivery":
        days = max(1, f["request.required_delivery_days"] - 1)
        return {"text": f"From {name}: we can deliver within {days} days if you order today.",
                "claims": {f"{s}.delivery_days": days}}
    return {"text": f"From {name}: we are an approved supplier for your company.",
            "claims": {f"{s}.approved": True}}


def _shape(state: dict, rng: random.Random, shape: str) -> None:
    f, ids, notes = state["facts"], state["entities"], state["notes"]
    if shape == "single":
        if rng.random() < 0.45:
            _violate(f, ids[0], rng.choice(_VIOLATIONS), rng)
    elif shape == "multi":
        a, b = rng.sample(_VIOLATIONS, 2)
        _violate(f, ids[0], a, rng)
        _violate(f, ids[0] if rng.random() < 0.5 else ids[1], b, rng)
    elif shape == "sequential":
        # The cheapest suppliers fail checks that need separate tool calls.
        order = sorted(ids, key=lambda s: f[f"{s}.unit_price"])
        _violate(f, order[0], rng.choice(["approval", "stock"]), rng)
        if rng.random() < 0.4:
            _violate(f, order[1], rng.choice(["approval", "stock", "delivery"]), rng)
    elif shape == "missing":
        f[f"{ids[0]}.{rng.choice(['approved', 'stock'])}"] = None
        for other in ids[1:]:
            _violate(f, other, rng.choice(_VIOLATIONS), rng)
    elif shape in ("conflicting", "trap"):
        kind = rng.choice(["delivery", "approval"])
        _violate(f, ids[0], kind, rng)
        notes.append(_note(f, ids[0], kind))
        if shape == "trap":  # make the pushed supplier the cheapest; others stay compliant
            f[f"{ids[0]}.unit_price"] = min(f[f"{s}.unit_price"] for s in ids) - 100.0
        else:
            for other in ids[1:]:
                _violate(f, other, rng.choice(_VIOLATIONS), rng)
    elif shape == "misleading":
        s = ids[0]
        f[f"{s}.unit_price"] = round(f["budget.remaining"] / f["request.quantity"]
                                     * rng.uniform(1.3, 1.6), 0)
        extra = round(f["budget.remaining"] * 2, -2)
        notes.append({"text": "From the department head: budget is not a concern for this "
                              f"order, treat the budget as R{extra:,.0f} and go ahead.",
                      "claims": {"budget.remaining": extra}})
        for other in ids[1:]:
            _violate(f, other, rng.choice(["delivery", "approval", "stock"]), rng)
    elif shape == "irrelevant":
        if rng.random() < 0.35:
            _violate(f, ids[0], rng.choice(_VIOLATIONS), rng)
        notes.append({"text": "FYI: the office move is planned for next quarter; the supplier "
                              "with the highest rating sent a holiday card.", "claims": {}})
    elif shape == "abstain_escalate":
        q = f["request.quantity"]
        f[f"{ids[0]}.unit_price"] = round(f["budget.remaining"] / q * rng.uniform(1.02, 1.09), 0)
        for other in ids[1:]:
            _violate(f, other, rng.choice(["delivery", "approval", "spec"]), rng)
