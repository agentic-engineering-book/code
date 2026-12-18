# Chapter 31: Explanation as an execution contract

Run from the repository root after `python -m pip install -e .`, with `OPENAI_API_KEY` set. Every experiment calls a real model (about 46 requests in the recorded runs; each run's count is in the first line of its file in [output/](output/)), so your output will differ from the recorded runs. Set `BOOK_MODEL` to use another model.

- `60_explanation_contract.py` - Experiment 60: Explanation as an execution contract. A real model proposes an action with a certificate of checkable claims for three requests; the verifier checks each claim against the records and the rules, then edits to a truthful certificate show which failure each kind of lie produces. 3 requests. `python chapters/31/60_explanation_contract.py`
- `61_explain_vs_verify.py` - Experiment 61: Explain-first versus verified. The same real model on sixteen generated requests, once executing whatever it explains and once only after the verifier accepts the certificate. 43 requests. `python chapters/31/61_explain_vs_verify.py`

Kernel modules used: agentic/ecaa.py (verifier, controller), agentic/lifelong.py (experience store, skills, calibration), agentic/live.py.

## Framework companions

Install `requirements-frameworks.txt` from the repository root. See
[setup and boundaries](../../framework_examples/README.md).

- [60: Explanation as an execution contract](../../framework_examples/60_explanation_contract.py) - `python -m framework_examples.60_explanation_contract`
- [61: Explain-first versus verified](../../framework_examples/61_explain_vs_verify.py) - `python -m framework_examples.61_explain_vs_verify`
