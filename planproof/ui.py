"""Local web UI: python -m planproof ui

A small web app on 127.0.0.1 (Python standard library only):
  - Home: a guided tour of the project, every number read from the saved sets.
  - Check images: drop in floor plan images, pick questions and edits, run the
    label-free check with a vision model, see every answer next to its image.
  - Browse results: every task set under out/ and samples/, with accuracy, a
    task browser, label-free verdicts and a one-click repeatability check.

API keys are read from environment variables only. The page is told whether a
key exists, never the key itself.
"""
from __future__ import annotations

import base64
import binascii
import io
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections import defaultdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .dashboard import EDIT_LABEL, EDIT_ORDER
from .evaluate import load_tasks
from .factory import ANSWER_FORMAT
from .metamorphic import DEFAULT_QUESTIONS, DEFAULT_TRANSFORMS, IMAGE_EXT, TRANSFORMS

PAGE = Path(__file__).with_name("static") / "ui.html"
FONT_DIR = PAGE.parent / "fonts"            # Inter, Instrument Serif, JetBrains Mono (SIL OFL, licences alongside)
FONTS = frozenset(p.name for p in FONT_DIR.glob("*.woff2"))
SET_ROOTS = ("samples", "out")              # where task sets are looked for
FILE_ROOTS = ("samples", "out", "examples")  # the only folders the page can read files from
MAX_BODY = 80 * 1024 * 1024                 # one upload request
MAX_IMAGES = 12
MAX_QUESTIONS = 12
MAX_SIDE = 2400                             # larger uploads are scaled down
PAGE_SIZE = 24
CHECK_RPM = 10                              # requests per minute for checks (free tiers are strict)
KEY_ENV = {"gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY"}


class UIError(Exception):
    """A problem to show to the user (HTTP 400)."""


# ---------------------------------------------------------------- helpers

def _safe_name(name: str) -> str:
    stem = Path(name).stem or "image"
    return re.sub(r"[^A-Za-z0-9_-]+", "_", stem)[:60].strip("_") or "image"


def _keys() -> dict:
    return {p: bool(os.environ.get(env)) for p, env in KEY_ENV.items()}


def _within(root: Path, rel: str, allowed=FILE_ROOTS) -> Path:
    """Resolve rel under root, refusing anything outside the allowed folders."""
    rel = unquote(rel).replace("\\", "/").lstrip("/")
    p = (root / rel).resolve()
    for a in allowed:
        base = (root / a).resolve()
        if p == base or base in p.parents:
            return p
    raise UIError("path not allowed")


def _rel(root: Path, p: Path) -> str:
    return p.resolve().relative_to(root.resolve()).as_posix()


def _json_safe(x):
    if isinstance(x, (set, frozenset, tuple)):
        return sorted(_json_safe(v) for v in x) if isinstance(x, (set, frozenset)) else [_json_safe(v) for v in x]
    if isinstance(x, list):
        return [_json_safe(v) for v in x]
    if isinstance(x, dict):
        return {str(k): _json_safe(v) for k, v in x.items()}
    return x


def _load_evals(d: Path) -> dict:
    from .report import _load_evals as load
    return load(d)


def _order(t: str) -> int:
    return EDIT_ORDER.index(t) if t in EDIT_ORDER else len(EDIT_ORDER)


# ---------------------------------------------------------------- task sets

def find_sets(root: Path) -> list[dict]:
    """Every task set (a folder with manifest.json + tasks.jsonl) under samples/ and out/."""
    found = []
    for top in SET_ROOTS:
        base = root / top
        if not base.is_dir():
            continue
        for man in base.glob("**/manifest.json"):
            d = man.parent
            if len(d.relative_to(base).parts) > 3 or not (d / "tasks.jsonl").exists():
                continue
            try:
                m = json.loads(man.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            ev = d / "evals"
            models = sorted(e.name for e in ev.iterdir() if (e / "meta.json").exists()) if ev.is_dir() else []
            found.append({
                "path": _rel(root, d), "kind": m.get("kind", "answer_key"),
                "counts": m.get("counts", {}), "models": models,
                "dashboard": _rel(root, d / "dashboard.html") if (d / "dashboard.html").exists() else None,
                "ui_job": d.parent.name == "ui", "mtime": man.stat().st_mtime,
            })
    found.sort(key=lambda s: (not s["path"].startswith("samples"), not s["ui_job"], -s["mtime"]))
    return found


def _set_dir(root: Path, rel: str) -> Path:
    d = _within(root, rel, SET_ROOTS)
    if not (d / "manifest.json").exists() or not (d / "tasks.jsonl").exists():
        raise UIError("not a task set")
    return d


def _live_replies(d: Path) -> dict[str, dict[str, str]]:
    """Successful replies per model tag, read straight from responses.jsonl so a
    check that is still running shows its answers as they arrive."""
    out = {}
    ev = d / "evals"
    if not ev.is_dir():
        return out
    for tag_dir in sorted(ev.iterdir()):
        f = tag_dir / "responses.jsonl"
        if not f.exists():
            continue
        res = {}
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:                       # a line being written right now
                continue
            if r.get("error") is None:
                res[r["id"]] = r["reply"]
        meta = tag_dir / "meta.json"
        if meta.exists():
            keep = set(json.loads(meta.read_text(encoding="utf-8"))["task_ids"])
            res = {i: v for i, v in res.items() if i in keep}
        if res:
            out[tag_dir.name] = res
    return out


def meta_view(root: Path, d: Path) -> dict:
    """Label-free set: per question, every edited copy with the model's answer."""
    from .metamorphic import consistency

    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    tasks = {t["id"]: t for t in load_tasks(d)}
    by_group = defaultdict(list)
    for t in tasks.values():
        by_group[t["meta_group"]].append(t)
    for g in by_group.values():
        g.sort(key=lambda t: _order(t["transform"]))

    def img(t):
        return _rel(root, d / t["image"])

    def head(g, ts):
        return {"group": g, "question": ts[0]["question"], "family": ts[0]["family"], "answer": ts[0]["answer"],
                "answer_type": ts[0]["answer_type"], "compass_rot": ts[0].get("knobs", {}).get("compass_rot")}

    models = []
    for tag, replies in _live_replies(d).items():
        cons = consistency(tasks, replies)
        groups, seen = [], set()
        for row in cons["rows"]:
            ts = by_group[row["group"]]
            seen.add(row["group"])
            right = row.get("right", {})
            groups.append({**head(row["group"], ts), "status": row["status"],
                           "pending": sum(t["id"] not in replies for t in ts),
                           "versions": [{"transform": t["transform"], "image": img(t), "reply": replies.get(t["id"]),
                                         "answered": t["id"] in replies,
                                         "parsed": row["answers"].get(t["transform"]),
                                         "right": right.get(t["transform"]),
                                         "flipped": t["transform"] in row.get("flips", [])} for t in ts]})
        for g, ts in sorted(by_group.items()):          # no answer to the original yet
            if g not in seen:
                groups.append({**head(g, ts), "status": "pending", "pending": sum(t["id"] not in replies for t in ts),
                               "versions": [{"transform": t["transform"], "image": img(t), "reply": replies.get(t["id"]),
                                             "answered": t["id"] in replies} for t in ts]})
        rank = {"provably_wrong": 0, "unparsed": 1, "consistent": 2, "pending": 3}
        groups.sort(key=lambda g: (rank.get(g["status"], 4), g["pending"] > 0))
        summary = {k: cons[k] for k in ("groups", "judged", "unparsed", "provably_wrong")}
        summary["answers"] = sum(i in replies for i in tasks)
        summary["tasks"] = len(tasks)
        for k in ("validation", "north_up_test", "turn_away_test", "flip_rate_by_transform"):
            if k in cons:
                summary[k] = cons[k]
        models.append({"tag": tag, "summary": summary, "groups": groups})

    preview = [{**head(g, ts), "versions": [{"transform": t["transform"], "image": img(t)} for t in ts]}
               for g, ts in sorted(by_group.items())]
    return _json_safe({"kind": "metamorphic", "path": _rel(root, d), "counts": man.get("counts", {}),
                       "transforms": man.get("transforms", {}), "models": models, "preview": preview[:200]})


def answer_key_view(root: Path, d: Path) -> dict:
    """Answer-keyed set: accuracy per model and family, families for the task browser."""
    from .report import build_report

    man = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    rep = build_report(d)
    models = [{"tag": tag, "blind": m["blind"], "overall": m["overall"],
               "by_family": m["by_family"], "twins": m.get("twins")} for tag, m in rep["models"].items()]
    fams = sorted({t["family"] for t in load_tasks(d)})
    return _json_safe({"kind": "answer_key", "path": _rel(root, d), "counts": man.get("counts", {}),
                       "config": man.get("config", {}), "funnel": man.get("funnel"),
                       "families": fams, "models": models,
                       "dashboard": _rel(root, d / "dashboard.html") if (d / "dashboard.html").exists() else None})


def task_page(root: Path, d: Path, model: str | None, family: str | None, only_wrong: bool, offset: int) -> dict:
    from .grading import score

    res = {}
    if model:
        ev = _load_evals(d).get(model)
        if ev is None:
            raise UIError("unknown model")
        res = ev["res"]
    rows = []
    for t in load_tasks(d):
        if family and t["family"] != family:
            continue
        if model and t["id"] not in res:
            continue
        r = res.get(t["id"])
        s = score(t, r["reply"]) if r else None
        if only_wrong and (s is None or s["correct"] is not False):
            continue
        rows.append({"id": t["id"], "image": _rel(root, d / t["image"]), "question": t["question"],
                     "family": t["family"], "tier": t.get("tier"), "answer": t["answer"],
                     "knobs": t.get("knobs", {}), "variant": t.get("variant"),
                     "reply": r["reply"] if r else None, "parsed": s["parsed"] if s else None,
                     "correct": s["correct"] if s else None})
    return _json_safe({"total": len(rows), "offset": offset, "rows": rows[offset:offset + PAGE_SIZE]})


# ---------------------------------------------------------------- jobs

class Jobs:
    def __init__(self):
        self._jobs: dict[str, dict] = {}
        self._lock = threading.Lock()

    def add(self, **info) -> str:
        jid = uuid.uuid4().hex[:10]
        with self._lock:
            self._jobs[jid] = {"state": "running", "log": [], **info}
        return jid

    def update(self, jid, **info):
        with self._lock:
            self._jobs[jid].update(info)

    def log(self, jid, line):
        with self._lock:
            self._jobs[jid]["log"] = (self._jobs[jid]["log"] + [str(line)])[-40:]

    def get(self, jid) -> dict:
        with self._lock:
            if jid not in self._jobs:
                raise UIError("unknown job")
            return dict(self._jobs[jid])


def _decode_image(item: dict):
    from PIL import Image

    data = item.get("data", "")
    if "," in data:
        data = data.split(",", 1)[1]
    try:
        raw = base64.b64decode(data, validate=True)
        im = Image.open(io.BytesIO(raw))
        im.load()
    except (binascii.Error, ValueError, OSError):
        raise UIError(f"{item.get('name', 'file')} is not an image PIL can read")
    im = im.convert("RGB")
    if max(im.size) > MAX_SIDE:
        im.thumbnail((MAX_SIDE, MAX_SIDE))
    return im


def _clean_question(q: dict, i: int) -> dict:
    text = str(q.get("question", "")).strip()
    at = q.get("answer_type")
    if not text:
        raise UIError(f"question {i + 1} is empty")
    if at not in ANSWER_FORMAT:
        raise UIError(f"question {i + 1}: answer type must be one of {sorted(ANSWER_FORMAT)}")
    out = {"key": _safe_name(str(q.get("key") or f"q{i + 1}")), "question": text[:1000], "answer_type": at}
    choices = [c.strip() for c in q.get("choices") or [] if str(c).strip()]
    if choices:
        out["choices"] = choices
    ans = q.get("answer")
    if ans not in (None, ""):
        try:
            if at == "int":
                ans = int(str(ans).strip())
            elif at == "number":
                ans = float(str(ans).strip())
            elif at == "direction":
                ans = str(ans).strip().upper()
            elif at == "yesno":
                ans = str(ans).strip().lower()
            elif at == "set":
                ans = sorted(a.strip() for a in str(ans).split(",") if a.strip())
            else:
                ans = str(ans).strip()
        except ValueError:
            raise UIError(f"question {i + 1}: known answer doesn't match the answer type")
        out["answer"] = ans
    return out


def start_check(root: Path, jobs: Jobs, body: dict) -> dict:
    from .metamorphic import MetaConfig, build_meta

    images = body.get("images") or []
    if not images:
        raise UIError("add at least one image")
    if len(images) > MAX_IMAGES:
        raise UIError(f"at most {MAX_IMAGES} images at a time")
    questions = [_clean_question(q, i) for i, q in enumerate(body.get("questions") or [])]
    if not questions:
        raise UIError("pick at least one question")
    if len(questions) > MAX_QUESTIONS:
        raise UIError(f"at most {MAX_QUESTIONS} questions at a time")
    keys = [q["key"] for q in questions]
    if len(set(keys)) != len(keys):
        for i, q in enumerate(questions):
            q["key"] = f"{q['key']}_{i + 1}"
    transforms = [t for t in body.get("transforms") or [] if t in TRANSFORMS]
    if not transforms:
        raise UIError("pick at least one edit")
    provider = body.get("provider", "gemini")
    if provider not in KEY_ENV:
        raise UIError("provider must be gemini or openai")
    model = str(body.get("model") or "gemini-3.5-flash-lite").strip()
    base_url = (body.get("base_url") or "").strip() or None

    name = time.strftime("check-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
    out = root / "out" / "ui" / name
    (out / "input").mkdir(parents=True)
    used = set()
    for item in images:
        im = _decode_image(item)
        stem = _safe_name(item.get("name", "image"))
        while stem in used:
            stem += "_"
        used.add(stem)
        im.save(out / "input" / f"{stem}.png")
    with open(out / "questions.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for q in questions:
            fh.write(json.dumps(q, ensure_ascii=False) + "\n")
    # record paths relative to the project folder (so `verify` works from there) when we run in it
    here = Path.cwd().resolve() == root.resolve()
    arg = (lambda q: _rel(root, q)) if here else (lambda q: str(q.resolve()))
    man = build_meta(MetaConfig(transforms=transforms, images=arg(out / "input"),
                                questions=arg(out / "questions.jsonl")), out, log=lambda *_: None)
    total = man["counts"]["tasks"]
    rel = _rel(root, out)
    if not _keys()[provider]:
        jid = jobs.add(kind="check", path=rel, total=total, done=0, errors=0, state="no_key",
                       message=f"Set {KEY_ENV[provider]} and restart the UI to run a model. "
                               f"The edited copies were written to {rel}.")
        return {"job": jid, "path": rel, "total": total, "has_key": False}

    jid = jobs.add(kind="check", path=rel, total=total, done=0, errors=0, model=model, provider=provider)
    threading.Thread(target=_run_check, args=(root, jobs, jid, out, provider, model, base_url, total),
                     daemon=True).start()
    return {"job": jid, "path": rel, "total": total, "has_key": True}


def _count_replies(out: Path) -> tuple[int, int]:
    ok = err = 0
    for f in (out / "evals").glob("*/responses.jsonl"):
        seen = {}
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            seen[r["id"]] = seen.get(r["id"]) or r.get("error") is None
        ok += sum(seen.values())
        err += sum(not v for v in seen.values())
    return ok, err


def _run_check(root, jobs, jid, out, provider, model, base_url, total):
    from .evaluate import evaluate
    from .report import build_report, write_markdown

    stop = threading.Event()

    def watch():
        while not stop.wait(1.0):
            try:
                ok, err = _count_replies(out)
                jobs.update(jid, done=ok, errors=err)
            except (OSError, ValueError):
                pass

    threading.Thread(target=watch, daemon=True).start()
    try:
        evaluate(out, provider, model, workers=2, rpm=CHECK_RPM, base_url=base_url, log=lambda m: jobs.log(jid, m))
        ok, err = _count_replies(out)
        write_markdown(build_report(out), out)
        state = "done" if ok else "error"
        msg = None if ok else "The model returned no answers; see the log."
        if ok and err:
            msg = f"{err} calls failed (often the free quota). Run again later: cached answers are kept."
        jobs.update(jid, state=state, done=ok, errors=err, message=msg)
    except Exception as e:                               # shown on the page
        jobs.update(jid, state="error", message=str(e)[:400])
    finally:
        stop.set()


def start_verify(root: Path, jobs: Jobs, rel: str) -> dict:
    d = _set_dir(root, rel)
    jid = jobs.add(kind="verify", path=_rel(root, d))

    pkg_parent = str(Path(__file__).resolve().parents[1])
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(filter(None, [pkg_parent, os.environ.get("PYTHONPATH")]))}

    def go():
        try:
            r = subprocess.run([sys.executable, "-m", "planproof", "verify", "--out", _rel(root, d)],
                               cwd=root, env=env, capture_output=True, text=True, timeout=1800)
            lines = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()]
            jobs.update(jid, state="done", passed=r.returncode == 0, log=lines[-12:])
        except Exception as e:
            jobs.update(jid, state="error", message=str(e)[:400])

    threading.Thread(target=go, daemon=True).start()
    return {"job": jid}


# ---------------------------------------------------------------- overview (Home page numbers)

# Where the Home page reads its numbers: the full runs under out/ when they exist,
# else the small committed copies under samples/ (a fresh clone).
OVERVIEW_RUN = ("out/run200", "samples/run")
OVERVIEW_META = (("out/meta_dir", "samples/labelfree_directions"), ("out/meta_mix", "samples/labelfree_other"))
OVERVIEW_SELFTEST = ("out/selftest.json", "out/run200/selftest.json", "samples/run/selftest.json")
_overview_cache: dict = {}


def _first(root: Path, options, need="manifest.json") -> Path | None:
    for o in options:
        p = root / o
        if (p / need).exists() if need else p.exists():
            return p
    return None


def _stamp(paths) -> tuple:
    out = []
    for d in paths:
        if d is None:
            continue
        files = [d] if d.is_file() else [d / "manifest.json", *sorted(d.glob("evals/*/responses.jsonl"))]
        out += [(str(f), f.stat().st_mtime) for f in files if f.exists()]
    return tuple(out)


def _pick_group(view: dict, want) -> dict | None:
    for m in view["models"]:
        for g in m["groups"]:
            if want(g):
                return {**g, "model": m["tag"]}
    return None


def overview(root: Path) -> dict:
    """Headline numbers for the Home page, recomputed from saved data (cached until a file changes)."""
    from .report import build_report

    run = _first(root, OVERVIEW_RUN)
    metas = [_first(root, opts) for opts in OVERVIEW_META]
    st_path = _first(root, OVERVIEW_SELFTEST, need=None)
    key = _stamp([run, *metas, st_path])
    if _overview_cache.get("key") == key:
        return _overview_cache["value"]

    out: dict = {"run": None, "selftest": None, "label_free": [], "examples": {}}
    if run:
        man = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
        rep = build_report(run)
        ms = rep["models"]
        img = sorted((m["overall"]["n"], t) for t, m in ms.items() if not m["blind"] and not t.startswith("prior"))
        main = img[-1][1] if img else None
        blind = f"{main}-blind" if main and f"{main}-blind" in ms else None
        prior = next((t for t in ms if t.startswith("prior")), None)
        r = {"path": _rel(root, run), "counts": man.get("counts", {}), "config": man.get("config", {}),
             "funnel": man.get("funnel"), "repeat_files": len(man.get("image_sha256", {})),
             "main": main, "models": {}, "families": []}
        for role, tag in (("main", main), ("blind", blind), ("prior", prior)):
            if tag:
                r["models"][role] = {"tag": tag, **ms[tag]["overall"]}
        if main:
            m = ms[main]
            rot = m["curves"].get("compass_rot (direction tasks)", {})
            turned = [rot[k] for k in ("90", "180", "270") if k in rot]
            r["compass"] = {"up": rot.get("0"),
                            "turned": {"right": round(sum(t["acc"] * t["n"] for t in turned)),
                                       "n": sum(t["n"] for t in turned)} if turned else None}
            dims = m["curves"].get("show_dims (area tasks)", {})
            r["dims"] = {"printed": dims.get("True"), "scale_bar": dims.get("False")}
            r["curves"] = m["curves"]
            r["twins"] = m.get("twins")
            bfam = ms[blind]["by_family"] if blind else {}
            for f, x in sorted(m["by_family"].items()):
                r["families"].append({"family": f, "n": x["n"], "acc": x["acc"],
                                      "blind_acc": bfam.get(f, {}).get("acc")})
        all_tasks = load_tasks(run)
        base = [t for t in all_tasks if t.get("variant") in (None, "base")]
        # show a plan with visible damage, so the clean render and the model's copy differ
        sample = next((t for t in base if t.get("knobs", {}).get("degrade") == 3), base[0] if base else None)
        if sample:
            plan_tasks = [t for t in all_tasks if t["image"] == sample["image"]][:4]
            clean = run / "clean" / Path(sample["image"]).name
            out["examples"]["factory"] = {
                "image": _rel(root, run / sample["image"]),
                "clean": _rel(root, clean) if clean.exists() else None,
                "knobs": sample.get("knobs", {}),
                "tasks": [{"question": t["question"], "family": t["family"], "answer": t["answer"],
                           "tier": t.get("tier")} for t in plan_tasks]}
        out["run"] = r

    if st_path:
        st = json.loads(st_path.read_text(encoding="utf-8"))
        muts = [{"name": k, "caught": v.get("caught", 0), "missed": v.get("missed", 0), "na": v.get("n/a", 0)}
                for k, v in st.get("mutations", {}).items()]
        struct = [x for x in muts if "label" not in x["name"]]
        out["selftest"] = {"plans": st.get("plans"), "accepted": st.get("unmodified", {}).get("accepted", 0),
                           "caught": sum(x["caught"] for x in struct),
                           "tried": sum(x["caught"] + x["missed"] for x in struct), "mutations": muts}

    for md in metas:
        if md is None:
            continue
        rep = build_report(md)
        tags = [t for t, m in rep["models"].items() if "consistency" in m]
        if not tags:
            continue
        c = rep["models"][tags[0]]["consistency"]
        out["label_free"].append({"path": _rel(root, md), "model": tags[0],
                                  **{k: c.get(k) for k in ("groups", "judged", "unparsed", "provably_wrong",
                                                           "validation", "north_up_test", "turn_away_test",
                                                           "flip_rate_by_transform", "by_family")}})
        view = meta_view(root, md)
        if "direction" not in out["examples"]:
            g = _pick_group(view, lambda g: g["status"] == "provably_wrong" and any(
                v["transform"] == "north_up" and v.get("right") for v in g["versions"]) and any(
                v["transform"] == "orig" and v.get("right") is False for v in g["versions"]))
            if g:
                out["examples"]["direction"] = g
        if "other" not in out["examples"]:
            g = _pick_group(view, lambda g: g["status"] == "provably_wrong" and g["family"] != "direction" and any(
                v["transform"] == "pad" and v.get("flipped") for v in g["versions"]))
            if g:
                out["examples"]["other"] = g

    value = _json_safe(out)
    _overview_cache.update(key=key, value=value)
    return value


# ---------------------------------------------------------------- HTTP

def status(root: Path) -> dict:
    from . import __version__

    ex = root / "examples"
    plans = sorted(_rel(root, p) for p in (ex / "plans").glob("*") if p.suffix.lower() in IMAGE_EXT) \
        if (ex / "plans").is_dir() else []
    qfile = ex / "questions.jsonl"
    example_questions = [json.loads(l) for l in qfile.read_text(encoding="utf-8").splitlines() if l.strip()] \
        if qfile.exists() else []
    return {"version": __version__, "keys": _keys(), "key_env": KEY_ENV,
            "transforms": {k: v[1] for k, v in TRANSFORMS.items()}, "default_transforms": DEFAULT_TRANSFORMS,
            "edit_label": EDIT_LABEL, "default_questions": DEFAULT_QUESTIONS,
            "answer_types": ANSWER_FORMAT, "example_plans": plans, "example_questions": example_questions,
            "limits": {"images": MAX_IMAGES, "questions": MAX_QUESTIONS}}


def make_handler(root: Path, jobs: Jobs):
    root = Path(root).resolve()

    class Handler(BaseHTTPRequestHandler):
        server_version = "PlanProofUI"

        def log_message(self, fmt, *args):          # keep the terminal quiet
            pass

        def _send(self, code, body: bytes, ctype: str, extra=None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("X-Content-Type-Options", "nosniff")
            extra = dict(extra or {})
            self.send_header("Cache-Control", extra.pop("Cache-Control", "no-store"))
            for k, v in extra.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code=200):
            self._send(code, json.dumps(obj, default=str).encode("utf-8"), "application/json; charset=utf-8")

        def _local_only(self) -> bool:
            # refuse requests from other sites (DNS rebinding / cross-site POSTs)
            host = (self.headers.get("Host") or "").split(":")[0]
            if host not in ("127.0.0.1", "localhost", "[::1]"):
                self._json({"error": "forbidden host"}, 403)
                return False
            origin = self.headers.get("Origin")
            if origin and urlparse(origin).hostname not in ("127.0.0.1", "localhost", "::1"):
                self._json({"error": "forbidden origin"}, 403)
                return False
            return True

        def do_GET(self):
            if not self._local_only():
                return
            u = urlparse(self.path)
            q = {k: v[-1] for k, v in parse_qs(u.query).items()}
            try:
                if u.path in ("/", "/index.html"):
                    self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8",
                               {"Content-Security-Policy": "default-src 'self'; img-src 'self' data: blob:; "
                                "style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'"})
                elif u.path.startswith("/fonts/") and u.path[len("/fonts/"):] in FONTS:
                    self._send(200, (FONT_DIR / u.path[len("/fonts/"):]).read_bytes(), "font/woff2",
                               {"Cache-Control": "public, max-age=86400"})
                elif u.path == "/api/status":
                    self._json(status(root))
                elif u.path == "/api/overview":
                    self._json(overview(root))
                elif u.path == "/api/sets":
                    self._json(find_sets(root))
                elif u.path == "/api/set":
                    d = _set_dir(root, q.get("path", ""))
                    kind = json.loads((d / "manifest.json").read_text(encoding="utf-8")).get("kind")
                    self._json(meta_view(root, d) if kind == "metamorphic" else answer_key_view(root, d))
                elif u.path == "/api/tasks":
                    d = _set_dir(root, q.get("path", ""))
                    self._json(task_page(root, d, q.get("model") or None, q.get("family") or None,
                                         q.get("only_wrong") == "1", max(0, int(q.get("offset", 0) or 0))))
                elif u.path == "/api/job":
                    self._json(jobs.get(q.get("id", "")))
                elif u.path.startswith("/files/"):
                    p = _within(root, u.path[len("/files/"):])
                    if not p.is_file():
                        self._json({"error": "not found"}, 404)
                        return
                    ctype = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
                    self._send(200, p.read_bytes(), ctype, {"Cache-Control": "private, max-age=600"})
                else:
                    self._json({"error": "not found"}, 404)
            except (UIError, SystemExit) as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:                   # never leave the page hanging
                self._json({"error": f"{type(e).__name__}: {e}"[:400]}, 500)

        def do_POST(self):
            if not self._local_only():
                return
            u = urlparse(self.path)
            try:
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_BODY:
                    raise UIError("upload too large (80 MB at most)")
                if "application/json" not in (self.headers.get("Content-Type") or ""):
                    raise UIError("expected JSON")
                body = json.loads(self.rfile.read(n) or b"{}")
                if u.path == "/api/check":
                    self._json(start_check(root, jobs, body))
                elif u.path == "/api/verify":
                    self._json(start_verify(root, jobs, body.get("path", "")))
                else:
                    self._json({"error": "not found"}, 404)
            except (UIError, SystemExit) as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:
                self._json({"error": f"{type(e).__name__}: {e}"[:400]}, 500)

    return Handler


def serve(root: Path = Path("."), port: int = 8770, open_browser: bool = True) -> int:
    root = Path(root).resolve()
    os.chdir(root)                       # task sets record paths relative to the project folder
    jobs = Jobs()
    srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(root, jobs))
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    keys = ", ".join(f"{p} key {'found' if v else 'not set'}" for p, v in _keys().items())
    print(f"PlanProof UI at {url}  ({keys})\nReading task sets from {root}. Press Ctrl+C to stop.")
    if open_browser:
        import webbrowser
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0
