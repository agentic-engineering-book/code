# Chapter 34: Memory and knowledge consolidation

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. Every experiment calls a real model (about 170 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `64_memory_forms.py` - Experiment 64: Forms of memory. No memory, raw episodes, lessons the model writes (admitted only after replay and retention tests), verifier rules next to the request, and the same rules in the system prompt. 110 requests. `python chapters/34/64_memory_forms.py`
- `65_forgetting_retention.py` - Experiment 65: Forgetting and retention. Lessons with an expiry time and a retrieval budget, measured on new kinds of request and on a retention suite of kinds the agent already handled. 60 requests. `python chapters/34/65_forgetting_retention.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [64: Forms of memory](../../framework_examples/64_memory_forms.py) - `python -m framework_examples.64_memory_forms`
- [65: Forgetting and retention](../../framework_examples/65_forgetting_retention.py) - `python -m framework_examples.65_forgetting_retention`
