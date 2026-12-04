"""Run a model over a generated task set, with caching and resumable progress."""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from .grading import score
from .models import BLIND_NOTE, Gemini, OpenAICompat, Prior, RateLimiter


def load_tasks(run_dir: Path) -> list[dict]:
    with open(run_dir / "tasks.jsonl", encoding="utf-8") as fh:
        return [json.loads(l) for l in fh]


def stratified_sample(tasks: list[dict], n: int | None) -> list[dict]:
    """Deterministic sample: equal share per family, twin partners kept together."""
    if not n or n >= len(tasks):
        return tasks
    key = lambda t: hashlib.sha256(t["id"].encode()).hexdigest()
    fams = sorted({t["family"] for t in tasks})
    per = max(1, n // len(fams))
    chosen = []
    for f in fams:
        chosen += sorted((t for t in tasks if t["family"] == f), key=key)[:per]
    groups = {t["twin_group"] for t in chosen if t.get("twin_group")}
    ids = {t["id"] for t in chosen}
    chosen += [t for t in tasks if t.get("twin_group") in groups and t["id"] not in ids]
    order = {t["id"]: i for i, t in enumerate(tasks)}
    return sorted(chosen, key=lambda t: order[t["id"]])


def tag_for(provider: str, model: str, blind: bool) -> str:
    t = f"{provider}-{model}" + ("-blind" if blind else "")
    return re.sub(r"[^A-Za-z0-9._-]+", "_", t)


def evaluate(run_dir: Path, provider: str, model: str, blind: bool = False, sample: int | None = None,
             workers: int = 1, rpm: float = 10, base_url: str | None = None, key_env: str | None = None,
             thinking: str | None = None, log=print) -> Path:
    run_dir = Path(run_dir)
    tasks = stratified_sample(load_tasks(run_dir), sample)
    tag = tag_for(provider, model if provider != "prior" else "majority", blind)
    out_dir = run_dir / "evals" / tag
    out_dir.mkdir(parents=True, exist_ok=True)
    resp_path = out_dir / "responses.jsonl"

    done = {}
    if resp_path.exists():
        for line in resp_path.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("error") is None:
                done[r["id"]] = r
    todo = [t for t in tasks if t["id"] not in done]
    log(f"[{tag}] {len(tasks)} tasks, {len(done)} cached, {len(todo)} to run")

    if provider == "prior":
        m = Prior(load_tasks(run_dir))
        ask = lambda t: m.ask_task(t)
    else:
        kw = {}
        if key_env:
            kw["key_env"] = key_env
        if provider == "gemini":
            m = Gemini(model, thinking=thinking, **kw)
        elif provider == "openai":
            m = OpenAICompat(model, base_url=base_url or "https://api.openai.com/v1", **kw)
        else:
            raise SystemExit(f"unknown provider {provider}")

        def ask(t):
            prompt = f"{t['prompt']}\n{BLIND_NOTE}" if blind else t["prompt"]
            return m.ask(prompt, None if blind else str(run_dir / t["image"]))

    limiter = RateLimiter(0 if provider == "prior" else rpm)
    lock = threading.Lock()
    fh = open(resp_path, "a", encoding="utf-8", newline="\n")

    def one(t):
        limiter.wait()
        t0 = time.time()
        try:
            reply, err = ask(t), None
        except Exception as e:                         # recorded, retried on next run
            reply, err = None, str(e)[:400]
        rec = {"id": t["id"], "reply": reply, "error": err, "latency_s": round(time.time() - t0, 2)}
        if err is None:
            rec.update(score(t, reply))
        with lock:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
        return rec

    n_ok = n_err = 0
    try:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = [ex.submit(one, t) for t in todo]
            for i, f in enumerate(as_completed(futs), 1):
                r = f.result()
                n_ok += r["error"] is None
                n_err += r["error"] is not None
                if r["error"] and n_err <= 3:
                    log(f"  error on {r['id']}: {r['error'][:200]}")
                if i % 20 == 0 or i == len(todo):
                    log(f"  {i}/{len(todo)} done ({n_err} errors)")
    finally:
        fh.close()

    meta = {"provider": provider, "model": model, "blind": blind, "sample": sample,
            "task_ids": [t["id"] for t in tasks], "base_url": base_url, "thinking": thinking}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return out_dir
