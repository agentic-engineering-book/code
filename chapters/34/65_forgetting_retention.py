"""Experiment 65 (Chapter 34): Expiry, retrieval budgets and retention."""
from agentic.live import OpenAIModel
from agentic.ecaa import PROPOSE, sample_tasks, system_prompt
from agentic.lifelong import ExperienceStore, evaluate, learn

KINDS = ("valid", "over_limit", "email_stock", "stale_quote", "unapproved",
         "low_stock")
TRAIN = sample_tasks(12, seed=35, prefix="T", kinds=KINDS)
LEARNED = sample_tasks(4, seed=351, prefix="N",
                       kinds=("over_limit", "email_stock"))
RETENTION = sample_tasks(6, seed=352, prefix="K",
                         kinds=("valid", "low_stock", "unapproved",
                                "over_budget", "slow_delivery", "off_spec"))
TTL = 20  # a lesson is forgotten 20 ticks after it was last promoted


def agent():
    return OpenAIModel(tools=[PROPOSE], tool_choice="required",
                       system=system_prompt())


def score(tasks, lessons):
    rows = evaluate(tasks, agent, lessons)
    return f"{sum(r['first_pass'] for r in rows)}/{len(rows)}"


store = ExperienceStore()
learn(store, TRAIN, agent, ttl=TTL)
for lesson in store.lessons():
    print(f"{lesson['key']:<20} promoted at t={lesson['promoted']:<3} "
          f"expires at t={lesson['expires']}")
now, later = len(TRAIN), len(TRAIN) + TTL + 5
alive, expired = store.retrieve(now), store.retrieve(later)
budget = store.retrieve(now, limit=1)
print(f"\nLessons retrieved at t={now}: {len(alive)}; at t={later}: "
      f"{len(expired)}; with a budget of one: {len(budget)}")
print(f"\n{'new kinds (over limit, email stock)':<38}first pass")
print(f"  {'before learning (no lessons)':<36}{score(LEARNED, ())}")
print(f"  {f'lessons alive (t={now})':<36}{score(LEARNED, alive)}")
print(f"  {'retrieval budget of one lesson':<36}{score(LEARNED, budget)}")
print(f"  {f'lessons expired (t={later})':<36}{score(LEARNED, expired)}")
print(f"\n{'kinds it already handled (retention)':<38}first pass")
print(f"  {'without lessons':<36}{score(RETENTION, ())}")
print(f"  {'with every lesson':<36}{score(RETENTION, alive)}")
