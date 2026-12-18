# Chapter 37: Formal safety and supervisory control

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. Every experiment calls a real model (about 14 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `70_exhaustive_check.py` - Experiment 70: Exhaustive checking. Every state of a 480-state grid with true and lying certificates for every action, then a real model on eight of the states. 8 requests. `python chapters/37/70_exhaustive_check.py`
- `71_concurrent_commits.py` - Experiment 71: Concurrent commits. Two teams race for the same shelf stock; a lost reply is reconciled from the system of record instead of retried. 6 requests. `python chapters/37/71_concurrent_commits.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [70: Exhaustive checking](../../framework_examples/70_exhaustive_check.py) - `python -m framework_examples.70_exhaustive_check`
- [71: Concurrent commits](../../framework_examples/71_concurrent_commits.py) - `python -m framework_examples.71_concurrent_commits`
