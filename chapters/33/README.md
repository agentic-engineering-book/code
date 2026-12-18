# Chapter 33: Continual learning without weight updates

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. The experiment calls a real model (about 65 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `63_continual_learning.py` - Experiment 63: Continual learning without weight updates. Rules the verifier saw broken become lessons in a SQLite store; a new session reopens the file and a frozen model is evaluated on held-out requests with and without them. 65 requests. `python chapters/33/63_continual_learning.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [63: Continual learning without weight updates](../../framework_examples/63_continual_learning.py) - `python -m framework_examples.63_continual_learning`
