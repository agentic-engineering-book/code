"""Run experiments that call a real model and record what they printed.

A real model's answer changes from run to run, so the book prints one
recorded run. The output of chapters/01/01_llm_call.py is saved as
chapters/01/output/01_llm_call.txt, with the model, the date and the number
of requests and tokens in a header comment that the book leaves out.

    python tools/record_output.py chapters/01/01_llm_call.py [...]

Requires OPENAI_API_KEY and makes paid requests.
"""
from datetime import datetime, timezone
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from agentic.live import MODEL  # noqa: E402


# Runs the script as __main__ and counts every Chat Completions request it
# makes, whichever adapter sends it (agentic.live or Agent Studio's provider).
COUNTED = """
import atexit, json, os, runpy, sys, threading
from openai.resources.chat.completions import Completions
calls, lock, create = [], threading.Lock(), Completions.create
def counted(self, *args, **kwargs):
    response = create(self, *args, **kwargs)
    usage = getattr(response, "usage", None)
    with lock:
        calls.append(usage.prompt_tokens + usage.completion_tokens
                     if usage else 0)
    return response
Completions.create = counted
def report():
    with open(os.environ["BOOK_USAGE"], "w") as out:
        json.dump({"requests": len(calls), "tokens": sum(calls)}, out)
atexit.register(report)
sys.argv = sys.argv[1:]
sys.path[0] = os.path.dirname(sys.argv[0])
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def record(script):
    script = (ROOT / script).resolve()
    with tempfile.TemporaryDirectory() as folder:
        usage = Path(folder) / "usage.json"
        env = {**os.environ, "PYTHONPATH": str(ROOT),
               "PYTHONIOENCODING": "utf-8", "BOOK_USAGE": str(usage)}
        done = subprocess.run([sys.executable, "-c", COUNTED, str(script)],
                              cwd=ROOT, env=env, capture_output=True,
                              text=True, encoding="utf-8")
        if done.returncode:
            sys.exit(f"{script.name} failed:\n{done.stderr}")
        counts = json.loads(usage.read_text())
    date = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    target = script.parent / "output" / f"{script.stem}.txt"
    target.parent.mkdir(exist_ok=True)
    target.write_text(f"# model {MODEL}, run {date}, {counts['requests']} "
                      f"requests, {counts['tokens']} tokens\n{done.stdout}",
                      encoding="utf-8")
    print(f"--- {target.relative_to(ROOT).as_posix()}\n{done.stdout}")


if __name__ == "__main__":
    for path in sys.argv[1:]:
        record(path)
