# Chapter 32: Deterministic agent control

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. The experiment calls a real model (about 4 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `62_commit_boundary.py` - Experiment 62: The commit boundary. Permits bound to the certificate, the state of every record, the policy version and an expiry time: a state change, an edited certificate, an expired permit, a policy change and a replay are each blocked. 4 requests. `python chapters/32/62_commit_boundary.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [62: The commit boundary](../../framework_examples/62_commit_boundary.py) - `python -m framework_examples.62_commit_boundary`
