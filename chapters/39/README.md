# Chapter 39: Measuring controlled self-improvement

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. Every experiment calls a real model (about 792 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `75_architecture_comparison.py` - Experiment 75: Architecture comparison. Agent Studio's architectures on generated requests with a real model. 434 requests. `python chapters/39/75_architecture_comparison.py`
- `76_controlled_execution.py` - Experiment 76: Controlled execution. Strict verification against verification plus a permit-bound commit when the state changes between the two. 113 requests. `python chapters/39/76_controlled_execution.py`
- `77_memory_and_skills.py` - Experiment 77: Memory and skills. The controlled architecture with experience memory and verified skills added, compared on held-out requests. 245 requests. `python chapters/39/77_memory_and_skills.py`

Kernel modules used: agent_studio/ecaa (architectures A to E4), agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [75: Architecture comparison](../../framework_examples/75_architecture_comparison.py) - `python -m framework_examples.75_architecture_comparison`
- [76: Controlled execution](../../framework_examples/76_controlled_execution.py) - `python -m framework_examples.76_controlled_execution`
- [77: Memory and skills](../../framework_examples/77_memory_and_skills.py) - `python -m framework_examples.77_memory_and_skills`
