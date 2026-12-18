# Chapter 35: Verified skills and procedural learning

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. Every experiment calls a real model (about 52 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `66_verified_skill.py` - Experiment 66: A verified skill. The model writes a procedure from a fixed set of deterministic steps; the registry admits it only if it covers the rules broken in training; held-out requests with and without its findings. 50 requests. `python chapters/35/66_verified_skill.py`
- `67_unsafe_skills.py` - Experiment 67: Unsafe skills. A procedure written from a trace with an injected note, a stale policy, missing coverage and a repeated version are refused; a forged finding from an admitted skill is still only advice. 2 requests. `python chapters/35/67_unsafe_skills.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [66: A verified skill](../../framework_examples/66_verified_skill.py) - `python -m framework_examples.66_verified_skill`
- [67: Unsafe skills](../../framework_examples/67_unsafe_skills.py) - `python -m framework_examples.67_unsafe_skills`
