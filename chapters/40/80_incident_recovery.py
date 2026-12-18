"""Experiment 80 (Chapter 40): An incident drill for a governed agent."""
import textwrap

from agentic.live import OpenAIModel
from agentic.ecaa import (PROPOSE, Controller, explain, label, make_task,
                          propose, system_prompt)
from agentic.lifelong import ExperienceStore


def verified(controller, task, limit=4):
    """A real model proposes until the verifier accepts, or gives up."""
    feedback = ()
    for tries in range(1, limit + 1):
        model = OpenAIModel(tools=[PROPOSE], tool_choice="required",
                            system=system_prompt())
        cert = propose(model, controller.observe(task), feedback)
        failures, permit = controller.authorize(task, cert)
        if permit:
            if tries > 1:
                print(f"   (verified on proposal {tries})")
            return cert, permit
        feedback = explain(failures)
    print(f"   no verified proposal in {limit}: nothing may be committed")
    return None, None


def log(step, result):
    print(f"{step:<38}{result['status']:<9}"
          f"{', '.join(result.get('failures', [])[:2])}")


print("1. The controller restarts between authorization and commit")
task, listed = make_task("R80", quantity=10, stock=20)
controller = Controller(listed)
cert, permit = verified(controller, task)
if cert:
    print(f"   model proposes {label(cert['action'])}; permit issued")
    controller = Controller(listed)  # restarted: its permits are gone
    log("   commit with the pre-restart permit",
        controller.commit(task, cert, permit))
    cert, permit = verified(controller, task)
    if cert:
        log("   re-verified and committed",
            controller.commit(task, cert, permit))

print("2. Inventory is recounted while a request is in flight")
task, listed = make_task("R81", quantity=10, stock=20)
controller = Controller(listed)
cert, permit = verified(controller, task)
if cert:
    print(f"   model proposes {label(cert['action'])}; permit issued")
    controller.update("INV-R81", stock=4)
    log("   commit after the recount", controller.commit(task, cert, permit))
    cert, permit = verified(controller, task)
    if cert:
        log(f"   re-proposed: {label(cert['action'])}",
            controller.commit(task, cert, permit))
print(textwrap.fill("   audit: " + ", ".join(
    e for e, *_ in controller.audit), 78, subsequent_indent="     "))

print("3. A lesson is implicated in an incident review and quarantined")
store = ExperienceStore()
store.add_lesson("recount_rule", "If stock was recounted today, the action "
                 "must be purchase.", ["incident-80"], tick=1,
                 origin="incident review")
print(f"   retrievable before: {len(store.retrieve(tick=2))}")
store.set_status("recount_rule", "quarantined")
print(f"   retrievable after: {len(store.retrieve(tick=2))}")
for lesson in store.lessons():
    print(f"   kept for audit: {lesson['key']} v{lesson['version']}, "
          f"{lesson['status']}, from {lesson['sources']}")
