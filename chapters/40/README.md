# Chapter 40: A governed lifelong agent

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. Every experiment calls a real model (about 210 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `78_governed_lifecycle.py` - Experiment 78: A governed lifecycle. Two working days of one governed agent sharing a SQLite memory, against the second day with no memory. 52 requests. `python chapters/40/78_governed_lifecycle.py`
- `79_second_organization.py` - Experiment 79: A second organization. Lessons learned in one organization used in another with different limits: nothing, the lessons word for word, or the rules re-instantiated with the new organization's policy. 150 requests. `python chapters/40/79_second_organization.py`
- `80_incident_recovery.py` - Experiment 80: Incident recovery. A controller restart between authorization and commit, an inventory recount while a request is in flight, and a lesson quarantined after an incident review. 8 requests. `python chapters/40/80_incident_recovery.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [78: A governed lifecycle](../../framework_examples/78_governed_lifecycle.py) - `python -m framework_examples.78_governed_lifecycle`
- [79: A second organization](../../framework_examples/79_second_organization.py) - `python -m framework_examples.79_second_organization`
- [80: Incident recovery](../../framework_examples/80_incident_recovery.py) - `python -m framework_examples.80_incident_recovery`
