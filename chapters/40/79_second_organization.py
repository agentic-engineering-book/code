"""Experiment 79 (Chapter 40): Lessons in an organization with other rules."""
from collections import Counter

from agentic.live import OpenAIModel
from agentic.ecaa import (POLICY, PROPOSE, label, make_task, rule,
                          sample_tasks, system_prompt)
from agentic.lifelong import ExperienceStore, evaluate, learn

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock")
TRAIN = sample_tasks(12, seed=79, prefix="A", kinds=KINDS)
# Organization B: approval above R30,000 and quotes older than 14 days.
B = dict(POLICY, version="org-b/1", approval_limit=30_000,
         max_quote_age_days=14)
B_TASKS = [("over_limit", *make_task(f"B{i}", quantity=q, unit_price=p,
                                      budget=80_000, stock=50))
           for i, (q, p) in enumerate(((10, 4_000), (12, 3_500), (8, 4_500),
                                       (9, 4_200), (11, 3_900), (14, 2_800)),
                                      1)]
B_TASKS += [("stale_quote", *make_task(f"B{i}", quantity=5,
                                       quote_age_days=d))
            for i, d in enumerate((20, 25, 18, 28, 16, 22), 7)]
B_TASKS += [("email_stock", *make_task(f"B{i}", quantity=5, stock=None,
                                       email={"stock": 40}))
            for i in range(13, 19)]
B_TASKS += [("valid", *make_task(f"B{i}", quantity=q, unit_price=p))
            for i, (q, p) in enumerate(((5, 4_000), (6, 3_800), (4, 4_500),
                                        (5, 4_200), (3, 5_000), (6, 3_500)),
                                       19)]


def agent():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


store = ExperienceStore()
learn(store, TRAIN, agent)
learned = [lesson["key"] for lesson in store.lessons()]
print("lessons learned in organization A:\n  " + ", ".join(learned))
ARMS = {
    "nothing carried over": [],
    "A's lessons, word for word": store.retrieve(tick=len(TRAIN)),
    "A's rules, B's limits": [rule(key, B) for key in learned],
}
print(f"\n{'organization B, memory used':<29}" + "".join(
    f"{k:>12}" for k in ("over limit", "stale", "email", "valid")))
proposed = {}
for name, lessons in ARMS.items():
    rows = evaluate(B_TASKS, agent, lessons, policy=B)
    proposed[name] = rows
    cells = []
    for kind in ("over_limit", "stale_quote", "email_stock", "valid"):
        mine = [r for r in rows if r["kind"] == kind]
        cells.append(f"{sum(r['first_pass'] for r in mine)}/{len(mine)}")
    print(f"{name:<29}" + "".join(f"{c:>12}" for c in cells))

print("\nfirst proposals for the valid requests (the answer is purchase):")
for name, rows in proposed.items():
    counts = Counter(label(r["first_action"]) for r in rows
                     if r["kind"] == "valid")
    print(f"  {name:<29}" + ", ".join(f"{a} {n}" for a, n in
                                      counts.most_common()))
