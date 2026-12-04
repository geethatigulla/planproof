"""Rebuild the committed sample outputs in samples/ and the inputs in examples/.

    python scripts/make_samples.py

samples/run is a complete 20-plan task set (seed 7). Its 86 questions are
byte-identical to the first 20 plans of the full 200-plan run, so the real
Gemini replies collected on the full run are copied in for those questions.
Then `python -m planproof verify --out samples/run` and the reports work from
a fresh clone, with no API key.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from planproof.cli import main  # noqa: E402

FULL = ROOT / "out" / "run200"           # the full run whose replies we reuse
SAMPLES = ROOT / "samples"
EXAMPLES = ROOT / "examples"


def copy_replies(src_run: Path, dst_run: Path) -> None:
    """Copy cached model replies for the questions that exist in dst_run."""
    ids = {json.loads(l)["id"] for l in (dst_run / "tasks.jsonl").read_text(encoding="utf-8").splitlines()}
    for ev in sorted((src_run / "evals").glob("*")):
        if not (ev / "meta.json").exists():
            continue
        keep = {}
        for line in (ev / "responses.jsonl").read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r["id"] in ids and r.get("error") is None:
                keep[r["id"]] = r
        if not keep:
            continue
        meta = json.loads((ev / "meta.json").read_text(encoding="utf-8"))
        meta["task_ids"] = [i for i in meta["task_ids"] if i in keep]
        meta["copied_from"] = f"out/{src_run.name}/evals/{ev.name}"
        d = dst_run / "evals" / ev.name
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "responses.jsonl", "w", encoding="utf-8", newline="\n") as fh:
            for i in meta["task_ids"]:
                fh.write(json.dumps(keep[i], ensure_ascii=False) + "\n")
        (d / "meta.json").write_text(json.dumps(meta, indent=2), encoding="utf-8", newline="\n")
        print(f"  {ev.name}: {len(keep)} replies")


def restore(stash_evals: Path, dst_run: Path) -> None:
    """Bring back evals that only exist on the sample (never overwrite freshly copied ones)."""
    if not stash_evals.exists():
        return
    for tag in stash_evals.iterdir():
        if not (dst_run / "evals" / tag.name).exists():
            shutil.copytree(tag, dst_run / "evals" / tag.name)
            print(f"  {tag.name}: kept replies collected on the sample")


def step(*argv) -> None:
    if main(list(argv)):
        raise SystemExit(f"failed: {' '.join(argv)}")


def build() -> None:
    import tempfile

    # keep replies that were collected directly on a sample set (not copied from out/)
    stash = Path(tempfile.mkdtemp(prefix="planproof_samples_"))
    for ev in SAMPLES.glob("*/evals"):
        shutil.copytree(ev, stash / ev.parent.name / "evals")
    if SAMPLES.exists():
        shutil.rmtree(SAMPLES)
    run = SAMPLES / "run"
    step("generate", "--n", "20", "--seed", "7", "--out", str(run.relative_to(ROOT)))
    step("selftest", "--n", "20", "--out", str((run / "selftest.json").relative_to(ROOT)))
    copy_replies(FULL, run)
    restore(stash / "run" / "evals", run)

    sets = [
        ("labelfree_directions", ["--families", "direction", "--transforms", "rot90", "rot180", "rot270"],
         ROOT / "out" / "meta_dir"),
        ("labelfree_other", ["--families", "room_count", "total_doors", "doors_of_room", "connected_rooms",
                             "room_area", "extreme_room", "entrance_room", "door_path", "area_audit",
                             "--sample", "20", "--transforms", "rot90", "pad", "jpeg", "--no-north-up"],
         None),                     # evaluated directly: python -m planproof eval --out samples/labelfree_other
    ]
    for name, args, src in sets:
        dst = SAMPLES / name
        step("meta", "--from-run", "samples/run", *args, "--out", str(dst.relative_to(ROOT)))
        if src is not None and src.exists():
            copy_replies(src, dst)
        restore(stash / name / "evals", dst)
        step("report", "--out", str(dst.relative_to(ROOT)))

    step("report", "--out", "samples/run")
    step("dashboard", "--out", "samples/run", "--include", "samples/labelfree_directions", "samples/labelfree_other")

    plans = EXAMPLES / "plans"
    if plans.exists():
        shutil.rmtree(plans)
    plans.mkdir(parents=True)
    for pid in ("fp00002", "fp00005", "fp00011"):
        shutil.copy(run / "images" / f"{pid}.png", plans / f"{pid}.png")
    print("samples/ and examples/plans rebuilt")


if __name__ == "__main__":
    build()
