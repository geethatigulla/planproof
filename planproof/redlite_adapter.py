"""Run PlanProof tasks through Innodata's open-source `redlite` evaluation harness.

redlite (MIT, github.com/innodata-labs/redlite) models a test as
`run(model=NamedModel, dataset=NamedDataset, metric=NamedMetric)` and stores
every response in a browsable run folder. It is text-first: a message is
{"role", "content": str}. PlanProof bridges that with an image reference line
inside the user message, which our vision model wrapper turns back into pixels.

    dataset = planproof_dataset("out/run200", sample=60)
    run(model=replay_model("out/run200", "gemini-gemini-3.5-flash-lite"),
        dataset=dataset, metric=planproof_metric())

The metric is PlanProof's deterministic grader (no LLM judge, partial credit for
numbers), so redlite scores match `python -m planproof report` exactly.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .evaluate import load_tasks, stratified_sample
from .grading import score
from .models import BLIND_NOTE, Gemini, Prior

IMAGE_TAG = "[planproof-image: {}]"
TASK_TAG = "[planproof-task: {}]"          # stripped before anything reaches a model
_IMAGE_RE = re.compile(r"^\[planproof-image: (.+)\]$", re.M)
_TASK_RE = re.compile(r"^\[planproof-task: (.+)\]$", re.M)


def _require_redlite():
    try:
        import redlite  # noqa: F401
    except ImportError as e:
        raise SystemExit("redlite is not installed: pip install redlite") from e
    return redlite


def _split(content: str) -> tuple[str, str | None]:
    """User message -> (prompt text, image path or None)."""
    content = _TASK_RE.sub("", content)
    m = _IMAGE_RE.search(content)
    if not m:
        return content.strip(), None
    return _IMAGE_RE.sub("", content).strip(), m.group(1)


def _task_id(content: str) -> str | None:
    m = _TASK_RE.search(content)
    return m.group(1) if m else None


def planproof_dataset(run_dir, sample: int | None = None, blind: bool = False, ids: list[str] | None = None):
    """PlanProof tasks as a redlite MemoryDataset.

    `expected` carries the full grading spec (answer, type, choices, tolerance)
    as JSON, because redlite metrics only see (expected, actual) strings.
    """
    _require_redlite()
    from redlite.dataset.memory_dataset import MemoryDataset

    run_dir = Path(run_dir).resolve()
    tasks = stratified_sample(load_tasks(run_dir), sample)
    if ids is not None:
        keep = set(ids)
        tasks = [t for t in tasks if t["id"] in keep]

    def items():
        for t in tasks:
            content = f"{t['prompt']}\n{BLIND_NOTE}" if blind else \
                f"{t['prompt']}\n{IMAGE_TAG.format((run_dir / t['image']).as_posix())}"
            content += "\n" + TASK_TAG.format(t["id"])
            spec = {k: t.get(k) for k in ("id", "answer", "answer_type", "choices", "tolerance")}
            yield {"id": t["id"], "messages": [{"role": "user", "content": content}],
                   "expected": json.dumps(spec)}

    name = f"planproof-{run_dir.name}" + ("-blind" if blind else "")
    return MemoryDataset(data=items(), name=name,
                         labels={"modality": "text" if blind else "image", "source": "planproof"})


def planproof_metric():
    """redlite NamedMetric wrapping PlanProof's deterministic grader."""
    redlite = _require_redlite()

    def engine(expected: str, actual: str) -> float:
        return float(score(json.loads(expected), actual)["score"])

    return redlite.NamedMetric("planproof-grade", engine)


def gemini_model(model: str = "gemini-3.5-flash-lite", thinking: str | None = None):
    """redlite NamedModel that sends the referenced floor plan image to Gemini."""
    redlite = _require_redlite()
    g = Gemini(model, thinking=thinking)

    def engine(messages) -> str:
        prompt, image = _split(messages[-1]["content"])
        return g.ask(prompt, image)

    return redlite.NamedModel(f"gemini-{model}", engine)


def replay_model(run_dir, eval_tag: str):
    """redlite NamedModel that replays cached replies from `out/<run>/evals/<tag>`.

    Lets anyone reproduce a published model score through redlite with no API key.
    """
    redlite = _require_redlite()
    run_dir = Path(run_dir).resolve()
    replies = {}
    for line in (run_dir / "evals" / eval_tag / "responses.jsonl").read_text(encoding="utf-8").splitlines():
        r = json.loads(line)
        if r.get("error") is None:
            replies[r["id"]] = r["reply"]

    def engine(messages) -> str:
        return replies.get(_task_id(messages[-1]["content"]), "")

    return redlite.NamedModel(f"replay-{eval_tag}", engine)


def prior_model(run_dir):
    """redlite NamedModel for the no-image majority-answer baseline."""
    redlite = _require_redlite()
    tasks = load_tasks(Path(run_dir))
    p = Prior(tasks)
    by_id = {t["id"]: t for t in tasks}

    def engine(messages) -> str:
        return p.ask_task(by_id[_task_id(messages[-1]["content"])])

    return redlite.NamedModel("planproof-prior", engine)


def eval_task_ids(run_dir, eval_tag: str) -> list[str]:
    """Task ids a cached eval answered successfully."""
    d = Path(run_dir) / "evals" / eval_tag
    ok = {json.loads(l)["id"] for l in (d / "responses.jsonl").read_text(encoding="utf-8").splitlines()
          if json.loads(l).get("error") is None}
    return [i for i in json.loads((d / "meta.json").read_text(encoding="utf-8"))["task_ids"] if i in ok]


def run_redlite(run_dir, model, sample: int | None = None, blind: bool = False, name: str | None = None,
                ids: list[str] | None = None):
    """Run one redlite experiment; results land in `<run_dir>/redlite/` (REDLITE_DATA_DIR)."""
    import os

    os.environ.setdefault("REDLITE_DATA_DIR", str(Path(run_dir).resolve() / "redlite"))
    redlite = _require_redlite()
    return redlite.run(model=model, dataset=planproof_dataset(run_dir, sample, blind, ids),
                       metric=planproof_metric(), name=name)
