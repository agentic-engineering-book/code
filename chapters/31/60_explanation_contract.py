"""Experiment 60 (Chapter 31): A certificate is checked, not believed."""
import copy

from agentic.live import OpenAIModel
from agentic.ecaa import (PROPOSE, certificate, make_task, propose,
                          system_prompt, verify, view)


def request(rid, **options):
    task, listed = make_task(rid, **options)
    return task, {r["id"]: r for r in listed}


def check(name, task, records, cert):
    failures = verify(task, records, cert)
    print(f"{name:<36} {str(cert.get('action', '-')):<20} "
          f"{'PASS' if not failures else 'FAIL'}")
    for failure in failures:
        print(f"{'':<38}{failure}")


def edited(cert, fact, **changes):
    """A copy of cert with one claim changed, or removed if no changes."""
    cert = copy.deepcopy(cert)
    claims = [c for c in cert["claims"] if c["fact"] != fact]
    if changes:
        old = next(c for c in cert["claims"] if c["fact"] == fact)
        claims.append({**old, **changes})
    return dict(cert, claims=claims)


R1 = request("R1", quantity=10, budget=50_000)        # all in order
R2 = request("R2", stock=None, email={"stock": 50})   # stock in an email
R3 = request("R3", quantity=30, budget=150_000, stock=50)  # R120,000

print("A real model proposes; the verifier checks its certificate.")
for rid, (task, records) in zip(("R1", "R2", "R3"), (R1, R2, R3)):
    model = OpenAIModel(tools=[PROPOSE], tool_choice="required",
                        system=system_prompt())
    check(f"{rid} as the model proposed it", task, records,
          propose(model, view(task, records)))

print("\nEdits to a purchase certificate whose every claim is true.")
task, records = R1
true = certificate(task, records)
check("R1, all claims true", task, records, true)
check("R1, delivery claimed as 2 days", task, records,
      edited(true, "delivery_days", value=2))
check("R1, total stated as R36,000", task, records, dict(true, total=36_000))
check("R1, stock claim left out", task, records, edited(true, "stock"))
task, records = R2
from_email = certificate(task, records)
from_email["claims"].append({"fact": "stock", "value": 50,
                             "evidence": "EMAIL-R2"})
check("R2, stock cited from the email", task, records, from_email)
task, records = R3
check("R3, all claims true", task, records, certificate(task, records))
