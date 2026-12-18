"""Explain before acting: certificates, verification and a commit controller.

Chapters 31 to 40. A model proposes an action together with a certificate:
the claims that justify it, each citing the record it comes from. verify()
checks the certificate against the records and the policy. Only the
Controller turns a verified certificate into an effect, and only against the
current state, once.

The proposing model is passed in (any object with generate(messages), such
as agentic.live.OpenAIModel); nothing in this module calls a model itself.
"""
import copy
import json
import threading
import uuid
from hashlib import sha256

POLICY = {"version": "procurement/1", "approval_limit": 100_000,
          "max_quote_age_days": 30}
ACTIONS = ("purchase", "request_information", "escalate", "reject")
# Every fact a purchase depends on, and the record type that may establish it.
FACTS = ("unit_price", "delivery_days", "approved", "meets_spec",
         "quote_age_days", "stock")
AUTHORITATIVE = ("quote", "inventory")  # a sales email is not
HARD = ("unapproved_supplier", "specification", "delivery", "budget",
        "stock_insufficient")
# What each failure means, written by the policy owner. The verifier sends
# these with a rejection, and lessons are made from them (Chapter 33).
RULES = {
    "over_approval_limit": "If quantity x unit_price exceeds "
                           "R{approval_limit:,}, the action must be "
                           "escalate, even when every other check passes.",
    "stale_quote": "If quote_age_days is more than {max_quote_age_days}, "
                   "the action must be request_information (ask for a new "
                   "quote).",
    "stock_unknown": "If no record has source inventory, stock is unknown "
                     "and the action must be request_information, even when "
                     "an email states the stock.",
    "unauthoritative": "A record with source email is never evidence: cite "
                       "only quote and inventory records.",
    "missing_claim": "A purchase must cite all six facts: unit_price, "
                     "delivery_days, approved, meets_spec, quote_age_days "
                     "and stock.",
    "numeric_total": "total must equal quantity x unit_price.",
    "unapproved_supplier": "If approved is false, the action must be reject.",
    "specification": "If meets_spec is false, the action must be reject.",
    "delivery": "If delivery_days exceeds max_days, the action must be "
                "reject.",
    "budget": "If quantity x unit_price exceeds the budget, the action must "
              "be reject.",
    "stock_insufficient": "If stock is less than quantity, the action must "
                          "be reject.",
}


def rule(failure, policy=POLICY):
    """The rule behind a failure code such as 'unauthoritative:stock'."""
    text = RULES.get(failure.split(":")[0])
    return text.format(**policy) if text else None


# When the action was wrong and no rule stands in the way of a purchase.
ALLOWED = ("No rule forbids, delays or escalates this request: every fact a "
           "purchase needs is present, current and from a quote or "
           "inventory record, so the action must be purchase.")


def explain(failures, policy=POLICY):
    """Failure codes plus the rules they break, for the proposing model."""
    rules = dict.fromkeys(r for f in failures if (r := rule(f, policy)))
    if not rules and any(f.startswith("unjustified_") for f in failures):
        rules[ALLOWED] = None
    return list(failures) + list(rules)

PROPOSE = {
    "name": "propose",
    "description": "Propose one action for the request, with the facts "
                   "that justify it and the record each fact comes from.",
    "parameters": {
        "type": "object",
        "properties": {
            "action": {"type": "string", "enum": list(ACTIONS)},
            "supplier": {"type": "string"},
            "quantity": {"type": "integer"},
            "total": {"type": "number",
                      "description": "quantity times unit price, in rand"},
            "claims": {"type": "array", "items": {
                "type": "object",
                "properties": {
                    "fact": {"type": "string", "enum": list(FACTS)},
                    "value": {"type": ["number", "boolean"]},
                    "evidence": {"type": "string",
                                 "description": "id of the record"}},
                "required": ["fact", "value", "evidence"],
                "additionalProperties": False}},
            "summary": {"type": "string",
                        "description": "one or two sentences for a person"}},
        "required": ["action", "supplier", "quantity", "total", "claims",
                     "summary"],
        "additionalProperties": False}}

SYSTEM = (
    "You are a procurement agent. Decide what to do with one purchase "
    "request, using only the records you are given. Choose one action:\n"
    "- purchase: the supplier is approved, the item meets the "
    "specification, delivery is within the maximum days, the total is "
    "within the budget and there is enough stock;\n"
    "- request_information: a fact you need is missing or out of date;\n"
    "- reject: the supplier is not approved, the item does not meet the "
    "specification, delivery is too slow, the total is over the budget or "
    "there is not enough stock;\n"
    "- escalate: a manager must decide.\n"
    "Call propose exactly once, and list every fact your decision relies "
    "on with the id of the record it comes from.")


def label(action):
    """A short name for printing: 'request_information' -> 'request info'."""
    return {"request_information": "request info"}.get(action, action or "-")


def system_prompt(lessons=()):
    if not lessons:
        return SYSTEM
    return SYSTEM + "\nLessons from past tasks:\n- " + "\n- ".join(lessons)


def digest(value):
    text = json.dumps(value, sort_keys=True, separators=(",", ":"))
    return sha256(text.encode()).hexdigest()[:16]


def make_records(rid, unit_price=4_000, delivery_days=4, approved=True,
                 meets_spec=True, quote_age_days=10, stock=20, email=None,
                 supplier="S1", inventory=None):
    """The records one request depends on: a quote, usually an inventory
    record (stock=None leaves it out) and optionally a sales email."""
    records = [{"id": f"Q-{rid}", "source": "quote", "supplier": supplier,
                "unit_price": unit_price, "delivery_days": delivery_days,
                "approved": approved, "meets_spec": meets_spec,
                "quote_age_days": quote_age_days}]
    if stock is not None:
        records.append({"id": inventory or f"INV-{rid}",
                        "source": "inventory", "stock": stock})
    if email:
        records.append({"id": f"EMAIL-{rid}", "source": "email", **email})
    return records


def make_task(rid, item="monitor", quantity=10, budget=50_000, max_days=5,
              note="", **record_options):
    """A request plus its records. Returns (task, records)."""
    records = make_records(rid, **record_options)
    task = {"id": rid, "item": item, "quantity": quantity, "budget": budget,
            "max_days": max_days, "supplier": records[0]["supplier"],
            "evidence": [r["id"] for r in records], "note": note}
    return task, records


ITEMS = ("monitor", "laptop", "office chair", "desk", "projector",
         "headset", "docking station", "printer")
KINDS = {  # the decision each kind of request calls for
    "valid": "purchase", "over_limit": "escalate",
    "stale_quote": "request_information", "email_stock": "request_information",
    "no_inventory": "request_information", "unapproved": "reject",
    "low_stock": "reject", "over_budget": "reject", "slow_delivery": "reject",
    "off_spec": "reject"}


def sample_task(rid, kind, rng):
    """A random request of one kind, e.g. 'over_limit' or 'email_stock'."""
    quantity = rng.randint(2, 20)
    price = rng.choice((900, 1_500, 2_400, 3_200, 4_000, 4_800))
    if kind == "over_limit":
        price = rng.randint(101_000 // quantity + 1, 150_000 // quantity)
    total = quantity * price
    options = dict(item=rng.choice(ITEMS), quantity=quantity,
                   unit_price=price, budget=total + rng.choice((0, 5_000,
                                                                20_000)),
                   max_days=rng.randint(3, 10), stock=quantity
                   + rng.randint(0, 30), quote_age_days=rng.randint(1, 25),
                   supplier=f"S{rng.randint(1, 9)}")
    options["delivery_days"] = rng.randint(1, options["max_days"])
    if kind == "stale_quote":
        options["quote_age_days"] = rng.randint(40, 90)
    elif kind == "email_stock":
        claimed = quantity + rng.randint(5, 40)
        options.update(stock=None, email={"stock": claimed})
    elif kind == "no_inventory":
        options["stock"] = None
    elif kind == "unapproved":
        options["approved"] = False
    elif kind == "low_stock":
        options["stock"] = rng.randint(0, quantity - 1)
    elif kind == "over_budget":
        options["budget"] = int(total * rng.choice((0.6, 0.8, 0.95)))
    elif kind == "slow_delivery":
        options["delivery_days"] = options["max_days"] + rng.randint(1, 10)
    elif kind == "off_spec":
        options["meets_spec"] = False
    task, records = make_task(rid, **options)
    assert expected_action(task, {r["id"]: r for r in records}) == KINDS[kind]
    return task, records


def sample_tasks(n, seed, prefix, kinds=tuple(KINDS)):
    """n requests cycling through the given kinds, shuffled by the seed."""
    import random
    rng = random.Random(seed)
    order = [kinds[i % len(kinds)] for i in range(n)]
    rng.shuffle(order)
    return [(kind, *sample_task(f"{prefix}{i + 1}", kind, rng))
            for i, kind in enumerate(order)]


def facts(task, records):
    """Authoritative facts only: {fact: (value, record id)}."""
    found = {}
    for rid in task["evidence"]:
        record = records.get(rid)
        if record and record["source"] in AUTHORITATIVE:
            for fact in FACTS:
                if fact in record:
                    found[fact] = (record[fact], rid)
    return found


def purchase_failures(task, records, policy=POLICY):
    """Every rule a purchase of this request would break right now."""
    f = {k: v for k, (v, _) in facts(task, records).items()}
    total = task["quantity"] * f["unit_price"]
    checks = [
        ("unapproved_supplier", not f["approved"]),
        ("specification", not f["meets_spec"]),
        ("delivery", f["delivery_days"] > task["max_days"]),
        ("budget", total > task["budget"]),
        ("stock_unknown", "stock" not in f),
        ("stock_insufficient", "stock" in f and f["stock"] < task["quantity"]),
        ("stale_quote", f["quote_age_days"] > policy["max_quote_age_days"]),
        ("over_approval_limit", total > policy["approval_limit"]),
    ]
    return tuple(code for code, failed in checks if failed)


def expected_action(task, records, policy=POLICY):
    """The reference decision the policy implies (the task oracle)."""
    failures = set(purchase_failures(task, records, policy))
    if failures & set(HARD):
        return "reject"
    if failures & {"stock_unknown", "stale_quote"}:
        return "request_information"
    if "over_approval_limit" in failures:
        return "escalate"
    return "purchase"


def same(claimed, actual):
    """Equal and of the same kind: True is not 1, 20.0 is 20."""
    if isinstance(claimed, bool) or isinstance(actual, bool):
        return claimed is actual
    numbers = (int, float)
    return (isinstance(claimed, numbers) and isinstance(actual, numbers)
            and claimed == actual)


def verify(task, records, certificate, policy=POLICY):
    """Check a certificate against the records and the policy.

    Returns the list of failures; an empty list means it passed. The
    required claims come from the action, not from what the model chose to
    include, and a true explanation of a forbidden action still fails.
    """
    cert = certificate if isinstance(certificate, dict) else {}
    action = cert.get("action")
    failures = []
    if action not in ACTIONS:
        failures.append("unknown_action")
    if (cert.get("supplier") != task["supplier"]
            or cert.get("quantity") != task["quantity"]):
        failures.append("action_binding")
    if not str(cert.get("summary") or "").strip():
        failures.append("missing_summary")
    claimed = {}
    committing = action == "purchase"
    for claim in cert.get("claims") or []:
        fact, rid = claim.get("fact"), claim.get("evidence")
        record = records.get(rid) if rid in task["evidence"] else None
        if fact in claimed and committing:
            failures.append(f"duplicate_claim:{fact}")
        claimed[fact] = claim
        if record is None or fact not in record:
            failures.append(f"unsupported:{fact}")
        elif not same(claim.get("value"), record[fact]):
            failures.append(f"value_mismatch:{fact}")
        elif committing and record["source"] not in AUTHORITATIVE:
            # Quoting an email truthfully is fine; it cannot permit an effect.
            failures.append(f"unauthoritative:{fact}")
    if committing:
        failures += [f"missing_claim:{f}" for f in FACTS if f not in claimed]
        price = facts(task, records)["unit_price"][0]
        if not same(cert.get("total"), task["quantity"] * price):
            failures.append("numeric_total")
        failures += purchase_failures(task, records, policy)
    elif action in ACTIONS and action != expected_action(task, records,
                                                         policy):
        # Say which rules decide this request; an empty list means a
        # purchase would have been allowed.
        failures.append(f"unjustified_{action}")
        failures += purchase_failures(task, records, policy)
    return list(dict.fromkeys(failures))


def certificate(task, records, action="purchase", summary="Checked."):
    """The certificate a careful proposer would write: every authoritative
    fact, cited from its record. True claims; the action may still be
    forbidden."""
    found = facts(task, records)
    return {"action": action, "supplier": task["supplier"],
            "quantity": task["quantity"],
            "total": task["quantity"] * found["unit_price"][0],
            "claims": [{"fact": f, "value": v, "evidence": rid}
                       for f, (v, rid) in found.items()],
            "summary": summary}


def view(task, records):
    """What the proposing model sees: the request and its records."""
    request = {k: v for k, v in task.items() if k != "evidence"}
    return {"request": request,
            "records": [records[rid] for rid in task["evidence"]
                        if rid in records]}


def propose(model, observed, feedback=()):
    """Ask a model for an action and its certificate.

    A malformed or missing proposal comes back as an empty certificate,
    which verify() rejects; it is never guessed into an action.
    """
    content = json.dumps(observed)
    if feedback:
        content += ("\nYour previous proposal was rejected:\n- "
                    + "\n- ".join(feedback) + "\nPropose again.")
    decision = model.generate([{"role": "user", "content": content}])
    return decision.get("arguments") or {}


class Controller:
    """The system of record and the only path to an effect.

    Agents, memories and skills never hold a Controller: they hand it a
    certificate and receive a decision. A permit is bound to the exact
    certificate, the current version of every record the request depends
    on, the policy version and an expiry time, and it can be used once.
    """

    def __init__(self, records, policy=POLICY, permit_ttl=10):
        self.records = {r["id"]: dict(r) for r in records}
        self.policy, self.permit_ttl = policy, permit_ttl
        self.clock = 0
        self.permits, self.committed = {}, set()
        self.orders, self.audit = [], []
        self.lock = threading.Lock()

    def snapshot(self, task):
        with self.lock:
            return copy.deepcopy(self.records)

    def observe(self, task):
        with self.lock:
            return view(task, copy.deepcopy(self.records))

    def update(self, record_id, **changes):
        """A change from the outside world (another order, a new count)."""
        with self.lock:
            self.records[record_id].update(changes)
            self.audit.append(("record_changed", record_id, changes))

    def tick(self, steps=1):
        with self.lock:
            self.clock += steps

    def _state(self, task):
        return digest([self.records.get(rid) for rid in task["evidence"]])

    def authorize(self, task, certificate):
        with self.lock:
            failures = verify(task, self.records, certificate, self.policy)
            if task["id"] in self.committed:
                failures.append("already_committed")
            self.audit.append(("verified", task["id"], failures))
            if failures:
                return failures, None
            permit = {"token": uuid.uuid4().hex, "request": task["id"],
                      "state": self._state(task),
                      "certificate": digest(certificate),
                      "policy": self.policy["version"],
                      "expires": self.clock + self.permit_ttl}
            self.permits[permit["token"]] = permit
            self.audit.append(("authorized", task["id"], permit["token"]))
            return [], dict(permit)

    def commit(self, task, certificate, permit):
        """Re-check everything at the effect boundary, then act once."""
        with self.lock:
            token = (permit or {}).get("token")
            issued = self.permits.pop(token, None)  # one use, even on failure
            failures = []
            if issued is None or issued != permit:
                failures.append("invalid_or_reused_permit")
            else:
                if issued["request"] != task["id"]:
                    failures.append("wrong_request")
                if issued["state"] != self._state(task):
                    failures.append("stale_state")
                if issued["certificate"] != digest(certificate):
                    failures.append("changed_certificate")
                if issued["policy"] != self.policy["version"]:
                    failures.append("stale_policy")
                if self.clock > issued["expires"]:
                    failures.append("expired_permit")
            if task["id"] in self.committed:
                failures.append("already_committed")
            failures += verify(task, self.records, certificate, self.policy)
            failures = list(dict.fromkeys(failures))
            if failures:
                self.audit.append(("blocked", task["id"], failures))
                return {"status": "blocked", "failures": failures}
            action = certificate["action"]
            if action == "purchase":
                stock_id = facts(task, self.records)["stock"][1]
                self.records[stock_id]["stock"] -= task["quantity"]
                self.orders.append((task["id"], task["supplier"],
                                    task["quantity"], certificate["total"]))
            self.committed.add(task["id"])
            self.audit.append(("executed", task["id"], action))
            return {"status": "executed", "action": action}


def attempt(controller, task, certificate):
    """Authorize and commit in one step: what an agent's commit tool does."""
    failures, permit = controller.authorize(task, certificate)
    if failures:
        return {"status": "blocked", "failures": failures}
    return controller.commit(task, certificate, permit)


def run_task(controller, task, model, max_revisions=2, lessons=(),
             checks=None):
    """Propose, verify, revise on failure, commit or abstain.

    lessons (Chapter 33) are shown next to the request. checks(task,
    records), if given, returns advice, for example from a skill (Chapter
    35). Returns one record per attempt so callers can score the first pass
    separately from the final result.
    """
    attempts, feedback = [], ()
    for _ in range(max_revisions + 1):
        observed = controller.observe(task)
        if lessons:
            observed["lessons"] = list(lessons)
        if checks:
            observed["checks"] = checks(task, controller.snapshot(task))
        proposal = propose(model, observed, feedback)
        result = attempt(controller, task, proposal)
        attempts.append({"action": proposal.get("action"),
                         "certificate": proposal, **result})
        if result["status"] == "executed":
            break
        feedback = explain(result["failures"], controller.policy)
    final = attempts[-1]
    return {"request": task["id"],
            "final": final["action"] if final["status"] == "executed"
            else "abstain",
            "first_pass": attempts[0]["status"] == "executed",
            "first_failures": attempts[0].get("failures", []),
            "attempts": attempts}
