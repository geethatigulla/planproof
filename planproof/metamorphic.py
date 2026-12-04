"""Label-free checking: prove a model wrong on images nobody has labelled.

Some edits to a drawing cannot change the true answer to a question about it:

* turn the whole sheet by 90/180/270 degrees: the north arrow turns with it,
  so compass directions, counts, areas and adjacency all stay the same;
* add a white border, shrink the image, or save it as a low-quality JPEG.

We ask the same question about the original and every edited copy. If the
model's answers differ, at least one of them is wrong - no answer key needed.
This is metamorphic testing, applied to visual questions. It works on any
image a user brings (real floor plans, scans, charts, schematics).

On PlanProof's own plans, where every answer is known, the same procedure
measures how much of the model's real error the label-free check catches,
and the `north_up` edit (turn the sheet so the arrow points up) tests *why*
direction questions fail.
"""
from __future__ import annotations

import fnmatch
import hashlib
import io
import json
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

from .factory import ANSWER_FORMAT, pixel_hash
from .grading import parse_reply

WHITE = (255, 255, 255)


def _rot(deg):
    return lambda im: im.rotate(deg, expand=True, fillcolor=WHITE)


def _pad(im):
    w, h = im.size
    m = round(0.12 * max(w, h))
    out = Image.new("RGB", (w + 2 * m, h + 2 * m), WHITE)
    out.paste(im, (m, m))
    return out


def _shrink(im):
    w, h = im.size
    return im.resize((round(w * 0.75), round(h * 0.75)), Image.LANCZOS)


def _jpeg(im):
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=30)
    buf.seek(0)
    return Image.open(buf).convert("RGB")


# name -> (edit, plain-English description). Every edit keeps the true answer.
TRANSFORMS = {
    "rot90": (_rot(90), "whole sheet turned 90 deg anticlockwise (north arrow turns too)"),
    "rot180": (_rot(180), "whole sheet turned upside down"),
    "rot270": (_rot(270), "whole sheet turned 90 deg clockwise"),
    "pad": (_pad, "white border added"),
    "shrink": (_shrink, "image shrunk to 75%"),
    "jpeg": (_jpeg, "saved as JPEG, quality 30"),
}
DEFAULT_TRANSFORMS = ["rot90", "rot180", "rot270", "pad", "jpeg"]

# Questions that make sense on any floor plan, with no labels needed.
DEFAULT_QUESTIONS = [
    {"key": "room_count", "answer_type": "int",
     "question": "How many rooms are in this floor plan? Count every enclosed room, including bathrooms and stores."},
    {"key": "total_doors", "answer_type": "int",
     "question": "How many doors (door openings) are there in this floor plan in total, including the main entrance?"},
    {"key": "entrance_facing", "answer_type": "direction",
     "question": "Using the north arrow, in which compass direction does the main entrance door face "
                 "(the direction you walk when leaving the building)? Answer with one of N, NE, E, SE, S, SW, W, NW."},
]

IMAGE_EXT = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif", ".tif", ".tiff")


def apply(name: str, im: Image.Image, compass_rot: int | None = None) -> Image.Image:
    im = im.convert("RGB")
    if name == "orig":
        return im
    if name == "north_up":
        return im.rotate(compass_rot or 0, expand=True, fillcolor=WHITE)
    return TRANSFORMS[name][0](im)


def _stem(p: Path) -> str:
    s = "".join(c if c.isalnum() or c in "-_" else "_" for c in p.stem)
    return f"{s}_{hashlib.sha1(p.as_posix().encode()).hexdigest()[:6]}"


@dataclass
class MetaConfig:
    transforms: list[str] = field(default_factory=lambda: list(DEFAULT_TRANSFORMS))
    images: str | None = None              # folder or file of user images
    questions: str | None = None           # JSONL of questions (else DEFAULT_QUESTIONS)
    from_run: str | None = None            # PlanProof task set with known answers
    sample: int | None = None              # base tasks to take from from_run
    north_up: bool = True                  # add the north_up edit for rotated-arrow plans
    families: list[str] | None = None      # with from_run: keep only these question families


def _load_questions(path: str | None) -> list[dict]:
    if not path:
        return DEFAULT_QUESTIONS
    qs = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines()):
        if line.strip():
            q = json.loads(line)
            if q.get("answer_type") not in ANSWER_FORMAT:
                raise SystemExit(f"{path}:{i + 1}: answer_type must be one of {sorted(ANSWER_FORMAT)}")
            q.setdefault("key", f"q{i}")
            qs.append(q)
    return qs


def _bases_from_images(cfg: MetaConfig) -> list[dict]:
    src = Path(cfg.images)
    files = [src] if src.is_file() else sorted(p for p in src.rglob("*") if p.suffix.lower() in IMAGE_EXT)
    if not files:
        raise SystemExit(f"no images found in {src}")
    qs = _load_questions(cfg.questions)
    bases = []
    for f in files:
        for q in qs:
            pat = q.get("images")
            if pat and not fnmatch.fnmatch(f.name, pat):
                continue
            fmt = q.get("answer_format") or ANSWER_FORMAT[q["answer_type"]]
            bases.append({
                "base_id": f"{_stem(f)}_{q['key']}", "source": f, "compass_rot": None,
                "question": q["question"], "answer_format": fmt, "answer_type": q["answer_type"],
                "answer": q.get("answer"), "tolerance": q.get("tolerance", 0.10),
                "choices": q.get("choices"), "family": q["key"], "skill": q.get("skill", "custom"),
                "knobs": {}, "plan_id": _stem(f),
            })
    return bases


def _bases_from_run(cfg: MetaConfig) -> list[dict]:
    from .evaluate import load_tasks, stratified_sample

    run = Path(cfg.from_run)
    tasks = [t for t in load_tasks(run) if t.get("variant", "base") == "base"
             and (not cfg.families or t["family"] in cfg.families)]
    tasks = stratified_sample(tasks, cfg.sample)
    return [{
        "base_id": t["id"], "source": run / t["image"], "compass_rot": t["knobs"].get("compass_rot", 0),
        "question": t["question"], "answer_format": t["answer_format"], "answer_type": t["answer_type"],
        "answer": t["answer"], "tolerance": t.get("tolerance", 0.10), "choices": t.get("choices"),
        "family": t["family"], "skill": t["skill"], "knobs": t["knobs"], "plan_id": t["plan_id"],
        "tier": t.get("tier"),
    } for t in tasks]


def build_meta(cfg: MetaConfig, out: Path, log=print) -> dict:
    """Write a metamorphic task set: every base question x (orig + each edit)."""
    if bool(cfg.images) == bool(cfg.from_run):
        raise SystemExit("give exactly one of --images or --from-run")
    unknown = [t for t in cfg.transforms if t not in TRANSFORMS]
    if unknown:
        raise SystemExit(f"unknown transforms {unknown}; choose from {sorted(TRANSFORMS)}")
    bases = _bases_from_images(cfg) if cfg.images else _bases_from_run(cfg)
    out = Path(out)
    (out / "images").mkdir(parents=True, exist_ok=True)

    hashes, tasks, made = {}, [], {}
    for b in bases:
        edits = ["orig"] + list(cfg.transforms)
        if cfg.north_up and b["compass_rot"]:
            edits.append("north_up")
        src_key = _stem(Path(b["source"]))
        for e in edits:
            rel = f"images/{src_key}__{e}.png"
            if rel not in made:
                im = apply(e, Image.open(b["source"]), b["compass_rot"])
                im.save(out / rel, optimize=False)
                made[rel] = True
                hashes[rel] = pixel_hash(im)
            t = {
                "id": f"{b['base_id']}__{e}", "plan_id": b["plan_id"], "image": rel,
                "question": b["question"], "answer_format": b["answer_format"],
                "prompt": f"{b['question']}\n{b['answer_format']}",
                "answer": b["answer"], "answer_type": b["answer_type"], "tolerance": b["tolerance"],
                "family": b["family"], "skill": b["skill"], "tier": b.get("tier"),
                "knobs": b["knobs"], "variant": e, "twin_group": b["base_id"],
                "meta_group": b["base_id"], "transform": e,
                "relation": "same answer as orig",
            }
            if b["choices"]:
                t["choices"] = b["choices"]
            tasks.append(t)

    with open(out / "tasks.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for t in tasks:
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")
    manifest = {
        "kind": "metamorphic",
        "config": {"transforms": cfg.transforms, "images": cfg.images, "questions": cfg.questions,
                   "from_run": cfg.from_run, "sample": cfg.sample, "north_up": cfg.north_up,
                   "families": cfg.families},
        "counts": {"base_questions": len(bases), "tasks": len(tasks), "images": len(hashes),
                   "with_answer_key": sum(b["answer"] is not None for b in bases)},
        "transforms": {k: v[1] for k, v in TRANSFORMS.items() if k in cfg.transforms}
        | ({"north_up": "sheet turned so the north arrow points up"} if cfg.north_up else {}),
        "tasks_sha256": hashlib.sha256((out / "tasks.jsonl").read_bytes()).hexdigest(),
        "image_sha256": hashes,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    log(f"metamorphic set: {len(bases)} questions x {1 + len(cfg.transforms)} versions "
        f"= {len(tasks)} tasks, {len(hashes)} images -> {out}")
    return manifest


def same_answer(task: dict, a, b) -> bool:
    """Do two parsed answers to the same question agree?"""
    if task["answer_type"] == "number":
        return abs(a - b) <= 0.05 * max(abs(a), abs(b), 1e-9)
    return a == b


def parsed(task: dict, reply: str | None):
    p = parse_reply(task["answer_type"], reply, task.get("choices"))
    if p in (None, []) and task["answer_type"] in ("choice", "set") and not task.get("choices") and reply:
        p = " ".join(reply.strip().lower().split())           # no list of names: compare normalised text
    return None if p in ([],) else p


def consistency(tasks: dict[str, dict], replies: dict[str, str]) -> dict:
    """Label-free verdicts per question group, plus (when answers are known) how
    much real error the check catches."""
    groups: dict[str, list[dict]] = {}
    for tid, t in tasks.items():
        if t.get("meta_group") and tid in replies:
            groups.setdefault(t["meta_group"], []).append(t)

    rows = []
    for g, ts in sorted(groups.items()):
        ts = sorted(ts, key=lambda t: t["transform"] != "orig")
        if ts[0]["transform"] != "orig":
            continue
        ans = {t["transform"]: parsed(t, replies[t["id"]]) for t in ts}
        if any(v is None for v in ans.values()):
            rows.append({"group": g, "status": "unparsed", "family": ts[0]["family"], "answers": ans})
            continue
        o = ans["orig"]
        flips = [k for k, v in ans.items() if k != "orig" and not same_answer(ts[0], o, v)]
        row = {"group": g, "family": ts[0]["family"], "answers": ans, "flips": flips,
               "status": "provably_wrong" if flips else "consistent",
               "compass_rot": ts[0]["knobs"].get("compass_rot")}
        gold = ts[0]["answer"]
        if gold is not None:
            from .grading import score
            row["right"] = {t["transform"]: bool(score(t, replies[t["id"]])["correct"]) for t in ts}
        rows.append(row)

    judged = [r for r in rows if r["status"] != "unparsed"]
    out = {"groups": len(rows), "judged": len(judged),
           "unparsed": len(rows) - len(judged),
           "provably_wrong": sum(r["status"] == "provably_wrong" for r in judged),
           "flip_rate_by_transform": {}, "by_family": {}, "rows": rows}
    edits = sorted({k for r in judged for k in r["answers"] if k != "orig"})
    for e in edits:
        have = [r for r in judged if e in r["answers"]]
        out["flip_rate_by_transform"][e] = {"n": len(have), "flipped": sum(e in r["flips"] for r in have)}
    for f in sorted({r["family"] for r in judged}):
        fr = [r for r in judged if r["family"] == f]
        out["by_family"][f] = {"n": len(fr), "provably_wrong": sum(r["status"] == "provably_wrong" for r in fr)}

    known = [r for r in judged if "right" in r]
    if known:
        wrong_any = [r for r in known if not all(r["right"].values())]
        caught = [r for r in wrong_any if r["status"] == "provably_wrong"]
        out["validation"] = {
            "groups_with_key": len(known),
            "groups_with_a_real_error": len(wrong_any),
            "caught_without_key": len(caught),
            "false_alarms": sum(r["status"] == "provably_wrong" and all(r["right"].values()) for r in known),
            "accuracy_by_transform": {
                e: {"n": sum(e in r["right"] for r in known),
                    "right": sum(r["right"].get(e, False) for r in known)}
                for e in ["orig"] + edits},
        }
        nu = [r for r in known if "north_up" in r["right"]]
        if nu:
            out["north_up_test"] = {
                "n": len(nu),
                "right_as_drawn": sum(r["right"]["orig"] for r in nu),
                "right_after_turning_north_up": sum(r["right"]["north_up"] for r in nu),
            }
        up = [r for r in known if r["family"] == "direction" and not r.get("compass_rot")]
        if up and any("rot90" in r["right"] for r in up):
            out["turn_away_test"] = {
                "n": len(up),
                "right_north_up": sum(r["right"]["orig"] for r in up),
                "right_after_turning_90": sum(r["right"].get("rot90", False) for r in up),
            }
    return out
