# Chapter 36: Metacognition and adaptive verification

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. Every experiment calls a real model (about 174 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `68_confidence_calibration.py` - Experiment 68: Confidence calibration. The model's stated confidence against measured first-pass rates per group, scored with the Brier score. 48 requests. `python chapters/36/68_confidence_calibration.py`
- `69_adaptive_review.py` - Experiment 69: Adaptive review. Optional self-review never, always, or only for groups whose learned failure rate makes it worth its cost; the verifier runs every time. 126 requests. `python chapters/36/69_adaptive_review.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [68: Confidence calibration](../../framework_examples/68_confidence_calibration.py) - `python -m framework_examples.68_confidence_calibration`
- [69: Adaptive review](../../framework_examples/69_adaptive_review.py) - `python -m framework_examples.69_adaptive_review`
