"""Experiment 71 (Chapter 37): Two agents, one shelf, and a lost reply."""
import threading

from agentic.live import OpenAIModel
from agentic.ecaa import (PROPOSE, Controller, explain, make_task, propose,
                          system_prompt)

SHELF = "INV-SHELF"
team_a, records_a = make_task("A", quantity=12, inventory=SHELF)
team_b, records_b = make_task("B", quantity=12, inventory=SHELF)
controller = Controller(records_a + [r for r in records_b if r["id"] != SHELF])


def agent():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


def authorized(task, controller, feedback=()):
    """A real model proposes from the current state until verified."""
    for _ in range(3):
        cert = propose(agent(), controller.observe(task), feedback)
        failures, permit = controller.authorize(task, cert)
        if permit:
            return cert, permit
        feedback = explain(failures)
    raise SystemExit(f"{task['id']}: no verified proposal")


print(f"stock on the shelf: {controller.records[SHELF]['stock']}; "
      "teams A and B each want 12")
work = [(task, *authorized(task, controller))
        for task in (team_a, team_b)]
for task, cert, _ in work:
    print(f"  team {task['id']}: model proposes {cert['action']}, verified, "
          "permit issued")
results = {}
threads = [threading.Thread(target=lambda t=t, c=c, p=p: results.update(
    {t["id"]: controller.commit(t, c, p)})) for t, c, p in work]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()
for team, result in sorted(results.items()):
    print(f"  commit {team}: {result['status']} "
          f"{', '.join(result.get('failures', []))}")
print(f"stock now: {controller.records[SHELF]['stock']}; "
      f"orders: {len(controller.orders)}")

loser = next(t for t, c, _ in work if results[t["id"]]["status"] != "executed")
cert, permit = authorized(loser, controller)
print(f"team {loser['id']} re-proposes from the current state: "
      f"{cert['action']} -> {controller.commit(loser, cert, permit)['status']}")

print("\nA lost reply: the order went through but the caller never heard.")
spare, spare_records = make_task("C", quantity=2)
controller = Controller(spare_records)
cert, permit = authorized(spare, controller)
controller.commit(spare, cert, permit)  # the reply is lost
retry = controller.commit(spare, cert, permit)
print(f"  retry with the same permit: {retry['status']}")
print(f"    {', '.join(retry['failures'])}")
placed = [o for o in controller.orders if o[0] == "C"]
print(f"  reconcile from the system of record: {len(placed)} order for C")
