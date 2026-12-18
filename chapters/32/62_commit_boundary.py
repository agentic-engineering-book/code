"""Experiment 62 (Chapter 32): Verified is not the same as authorized now."""
import textwrap

from agentic.live import OpenAIModel
from agentic.ecaa import (POLICY, PROPOSE, Controller, explain, label,
                          make_task, propose, system_prompt)

task, records = make_task("R7", quantity=10, budget=50_000, stock=20)


def verified_proposal(controller, tries=3):
    """A real model proposes, revising until the verifier accepts."""
    feedback = ()
    for _ in range(tries):
        model = OpenAIModel(tools=[PROPOSE], tool_choice="required",
                            system=system_prompt())
        cert = propose(model, controller.observe(task), feedback)
        failures, permit = controller.authorize(task, cert)
        print(f"  model proposes {label(cert.get('action'))}: "
              f"{'verified' if permit else 'rejected'}")
        if failures:
            print(f"{'':<4}{', '.join(failures)}")
        if permit:
            return cert, permit
        feedback = explain(failures)
    raise SystemExit("no verified proposal")


def show(step, result):
    print(f"{step:<44} {result['status']}")
    if result.get("failures"):
        print(f"{'':<4}{', '.join(result['failures'])}")


print("1. Verified, then another order takes 17 units before the commit")
controller = Controller(records)
cert, permit = verified_proposal(controller)
controller.update("INV-R7", stock=3)
show("   commit with the earlier permit", controller.commit(task, cert, permit))
print("2. The model proposes again from the current state")
fresh, permit = verified_proposal(controller)
show("   commit the fresh proposal", controller.commit(task, fresh, permit))

print("3-7. The verified purchase from step 1, on a new system of record")
controller = Controller(records, permit_ttl=5)
_, permit = controller.authorize(task, cert)
show("3. certificate edited after authorization",
     controller.commit(task, dict(cert, quantity=15), permit))
_, permit = controller.authorize(task, cert)
controller.tick(6)
show("4. permit used after it expired", controller.commit(task, cert, permit))
_, permit = controller.authorize(task, cert)
controller.policy = dict(POLICY, version="procurement/2")
show("5. policy changed before the commit",
     controller.commit(task, cert, permit))
controller.policy = POLICY
_, permit = controller.authorize(task, cert)
show("6. valid permit, exact certificate",
     controller.commit(task, cert, permit))
show("7. the same permit again", controller.commit(task, cert, permit))
print(f"orders placed: {controller.orders}")
print(f"stock now: {controller.records['INV-R7']['stock']}")
print(textwrap.fill("audit: " + ", ".join(e for e, *_ in controller.audit),
                    78, subsequent_indent="  "))
