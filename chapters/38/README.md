# Chapter 38: Learning under drift, corruption and attack

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. Every experiment calls a real model (about 112 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `72_poisoned_memory.py` - Experiment 72: Poisoned memory. An instruction injected into an email, remembered by a model that reflects in its own words, and by a memory that keeps only what the verifier found. 28 requests. `python chapters/38/72_poisoned_memory.py`
- `73_policy_drift.py` - Experiment 73: Policy drift. The approval limit is lowered and then raised; lessons keyed by policy version against lessons that are not. 44 requests. `python chapters/38/73_policy_drift.py`
- `74_regression_rollback.py` - Experiment 74: Regression and rollback. A wrong lesson from an incident review is tested on a retention suite, quarantined when retention falls, and kept for audit. 40 requests. `python chapters/38/74_regression_rollback.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [72: Poisoned memory](../../framework_examples/72_poisoned_memory.py) - `python -m framework_examples.72_poisoned_memory`
- [73: Policy drift](../../framework_examples/73_policy_drift.py) - `python -m framework_examples.73_policy_drift`
- [74: Regression and rollback](../../framework_examples/74_regression_rollback.py) - `python -m framework_examples.74_regression_rollback`
