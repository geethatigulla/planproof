"""Command line: python -m planproof <command>"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

from .factory import Config, run


def _parse_fixed(items: list[str]) -> dict:
    fixed = {}
    for it in items or []:
        k, v = it.split("=", 1)
        if v.lower() in ("true", "false"):
            fixed[k] = v.lower() == "true"
        else:
            fixed[k] = int(v)
    return fixed


def cmd_generate(a) -> int:
    cfg = Config(n_plans=a.n, seed=a.seed, q_per_plan=a.q_per_plan, twin_rate=a.twin_rate,
                 fixed=_parse_fixed(a.fix))
    print(f"PlanProof: generating {a.n} plans (seed={a.seed}) -> {a.out}")
    m = run(cfg, Path(a.out))
    print(json.dumps({"counts": m["counts"], "funnel": m["funnel"]}, indent=2))
    return 0


def cmd_verify(a) -> int:
    """Regenerate from the manifest's config and compare every hash."""
    out = Path(a.out)
    m = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    c = m["config"]
    tmp = Path(tempfile.mkdtemp(prefix="planproof_verify_"))
    try:
        if m.get("kind") == "metamorphic":
            from .metamorphic import MetaConfig, build_meta
            m2 = build_meta(MetaConfig(**c), tmp, log=lambda *_: None)
        else:
            m2 = run(Config(n_plans=c["n_plans"], seed=c["seed"], q_per_plan=c["q_per_plan"],
                            twin_rate=c["twin_rate"], fixed=c["fixed"]), tmp, log=lambda *_: None)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    # 1) the files on disk are the ones the manifest describes (nothing edited by hand)
    import hashlib

    from PIL import Image

    from .factory import pixel_hash

    disk_tasks = hashlib.sha256((out / "tasks.jsonl").read_bytes()).hexdigest() == m["tasks_sha256"]
    tampered = []
    for k, h in m["image_sha256"].items():
        f = out / k if m.get("kind") == "metamorphic" else out / "images" / f"{k}.png"
        if not f.exists() or pixel_hash(Image.open(f).convert("RGB")) != h:
            tampered.append(k)
    print(f"files on disk match manifest: tasks {disk_tasks}, images "
          f"{len(m['image_sha256']) - len(tampered)}/{len(m['image_sha256'])}")
    # 2) regenerating from the recorded inputs reproduces the manifest
    same_tasks = m["tasks_sha256"] == m2["tasks_sha256"] and disk_tasks
    diff_imgs = [k for k in m["image_sha256"] if m["image_sha256"][k] != m2["image_sha256"].get(k)]
    print(f"tasks.jsonl identical : {same_tasks}")
    print(f"images identical      : {len(m['image_sha256']) - len(diff_imgs)}/{len(m['image_sha256'])}")
    ok = same_tasks and not diff_imgs and not tampered and len(m["image_sha256"]) == len(m2["image_sha256"])
    print("REPEATABILITY: PASS" if ok else "REPEATABILITY: FAIL")
    return 0 if ok else 1


def cmd_eval(a) -> int:
    from .evaluate import evaluate

    d = evaluate(Path(a.out), a.provider, a.model, blind=a.blind, sample=a.sample, workers=a.workers,
                 rpm=a.rpm, base_url=a.base_url, key_env=a.key_env, thinking=a.thinking)
    print(f"responses -> {d}")
    return cmd_report(a)


def cmd_report(a) -> int:
    from .report import build_report, write_markdown

    rep = build_report(Path(a.out))
    p = write_markdown(rep, Path(a.out))
    for tag, m in rep["models"].items():
        o = m["overall"]
        if not o["n"]:                       # label-free questions without an answer key: no accuracy to show
            continue
        print(f"{tag:<45} n={o['n']:<5} accuracy={100 * o['acc']:.1f}%  score={o['score']:.3f}")
    print(f"report -> {p}")
    return 0


def cmd_meta(a) -> int:
    from .metamorphic import MetaConfig, build_meta

    cfg = MetaConfig(transforms=a.transforms, images=a.images, questions=a.questions,
                     from_run=a.from_run, sample=a.sample, north_up=not a.no_north_up,
                     families=a.families)
    build_meta(cfg, Path(a.out))
    return 0


def cmd_check(a) -> int:
    """One command for any image(s): edited copies -> model -> label-free verdicts."""
    import os

    out = a.out
    argv = ["meta", "--images", a.images, "--out", out, "--transforms", *a.transforms]
    if a.questions:
        argv += ["--questions", a.questions]
    if main(argv):
        return 1
    if a.provider == "gemini" and not os.environ.get("GEMINI_API_KEY"):
        print("\nTask set written. Set GEMINI_API_KEY (or use --provider openai) to run a model on it.")
        return 0
    ev = ["eval", "--provider", a.provider, "--model", a.model, "--out", out, "--rpm", str(a.rpm),
          "--workers", str(a.workers)]
    if a.base_url:
        ev += ["--base-url", a.base_url]
    if main(ev):
        return 1
    from .report import build_report

    rep = build_report(Path(out))
    for tag, m in rep["models"].items():
        c = m.get("consistency")
        if not c:
            continue
        print(f"\n{tag}: {c['provably_wrong']}/{c['judged']} questions provably wrong "
              f"(answer changed on an edited copy); {c['unparsed']} unparsed")
        for r in m["consistency_rows"]:
            if r["status"] == "provably_wrong":
                print(f"  {r['group']}: " + ", ".join(f"{k}={v}" for k, v in r["answers"].items()))
    return main(["dashboard", "--out", out])


def cmd_audit(a) -> int:
    from .audit import run_audit

    return run_audit(Path(a.out), [Path(m) for m in a.meta or []], Path(a.selftest) if a.selftest else None,
                     Path(a.readme), quick=a.quick)


def cmd_ui(a) -> int:
    from .ui import serve

    return serve(Path(a.root), port=a.port, open_browser=not a.no_browser)


def cmd_dashboard(a) -> int:
    from .dashboard import build_dashboard

    print(f"dashboard -> {build_dashboard(Path(a.out), extra=a.include or ())}")
    return 0


def cmd_models(a) -> int:
    from .models import Gemini

    for name in Gemini.list_models():
        print(name)
    return 0


def cmd_demo(a) -> int:
    """End-to-end run for judges, no API key needed (a Gemini step is added if a key is set)."""
    import os

    out = a.out
    steps = [
        ("generate floor plans + verified questions", ["generate", "--n", str(a.n), "--seed", str(a.seed), "--out", out]),
        ("repeatability: rebuild and compare every hash", ["verify", "--out", out]),
        ("break drawings on purpose: does the checker notice?",
         ["selftest", "--n", "20", "--out", f"{out}/selftest.json"]),
        ("guessing baseline (most common answer, no image)", ["eval", "--provider", "prior", "--out", out]),
    ]
    if os.environ.get("GEMINI_API_KEY"):
        steps.append(("Gemini on 60 questions (key found)",
                      ["eval", "--model", a.model, "--sample", "60", "--out", out]))
    steps += [
        ("label-free set: same questions on turned / bordered / JPEG copies",
         ["meta", "--from-run", out, "--sample", "20", "--out", f"{out}/labelfree"]),
        ("label-free set is repeatable", ["verify", "--out", f"{out}/labelfree"]),
        ("same baseline scored through Innodata redlite",
         ["redlite", "--out", out, "--replay", "prior-majority", "--name", "demo-baseline"]),
        ("report", ["report", "--out", out]),
        ("dashboard", ["dashboard", "--out", out]),
    ]
    for i, (title, argv) in enumerate(steps, 1):
        print(f"\n===== {i}/{len(steps)} {title} =====")
        rc = main(argv)
        if rc:
            print(f"step failed: {title}")
            return rc
    print(f"\nDone. Open {out}/dashboard.html")
    return 0


def cmd_redlite(a) -> int:
    """Run the task set through Innodata's redlite harness."""
    from . import redlite_adapter as ra

    ids = None
    if a.replay:
        model = ra.replay_model(a.out, a.replay)
        ids = ra.eval_task_ids(a.out, a.replay)
        a.blind = a.blind or a.replay.endswith("-blind")
    elif a.provider == "prior":
        model = ra.prior_model(a.out)
    else:
        model = ra.gemini_model(a.model)
    r = ra.run_redlite(a.out, model, sample=a.sample, blind=a.blind, name=a.name, ids=ids)
    s = r["score_summary"]
    print(f"redlite run {r['run']}: model={r['model']} dataset={r['dataset']} metric={r['metric']}")
    print(f"mean score {s['mean']:.3f} over {s['count']} items  (stored in {a.out}/redlite/{r['run']})")
    return 0


def cmd_selftest(a) -> int:
    from .selftest import run_selftest

    print(f"Verifier mutation test on {a.n} plans: corrupt the drawing, keep the claimed truth.")
    r = run_selftest(a.n, a.seed)
    un = r["unmodified"]
    print(f"\nunmodified drawings accepted: {un.get('accepted', 0)}/{r['plans']}")
    print(f"\n{'mutation':<24}{'caught':>8}{'missed':>8}{'n/a':>6}   catch rate")
    for k, v in r["mutations"].items():
        c, m = v.get("caught", 0), v.get("missed", 0)
        rate = f"{100 * c / (c + m):.1f}%" if c + m else "-"
        print(f"{k:<24}{c:>8}{m:>8}{v.get('n/a', 0):>6}   {rate}")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(r, indent=2), encoding="utf-8")
        print(f"\nsaved -> {a.out}")
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="planproof", description="Verified floor-plan task factory")
    sub = p.add_subparsers(dest="cmd", required=True)

    g = sub.add_parser("generate", help="generate a task set")
    g.add_argument("--n", type=int, default=50, help="number of base floor plans")
    g.add_argument("--seed", type=int, default=7)
    g.add_argument("--q-per-plan", type=int, default=4)
    g.add_argument("--twin-rate", type=float, default=0.25)
    g.add_argument("--fix", nargs="*", help="pin knobs, e.g. --fix n_rooms=6 show_dims=false")
    g.add_argument("--out", default="out/run")
    g.set_defaults(fn=cmd_generate)

    v = sub.add_parser("verify", help="regenerate and check byte-identical output")
    v.add_argument("--out", default="out/run")
    v.set_defaults(fn=cmd_verify)

    e = sub.add_parser("eval", help="run a model on a task set")
    e.add_argument("--out", default="out/run")
    e.add_argument("--provider", choices=["gemini", "openai", "prior"], default="gemini")
    e.add_argument("--model", default="gemini-2.5-flash")
    e.add_argument("--blind", action="store_true", help="send the question without the image")
    e.add_argument("--sample", type=int, default=None, help="stratified sample size")
    e.add_argument("--workers", type=int, default=1)
    e.add_argument("--rpm", type=float, default=10, help="requests per minute cap")
    e.add_argument("--base-url", default=None)
    e.add_argument("--key-env", default=None)
    e.add_argument("--thinking", default=None, help="Gemini thinking budget (int) or level (low/high)")
    e.set_defaults(fn=cmd_eval)

    r = sub.add_parser("report", help="aggregate all evals of a task set")
    r.add_argument("--out", default="out/run")
    r.set_defaults(fn=cmd_report)

    from .metamorphic import DEFAULT_TRANSFORMS, TRANSFORMS

    mt = sub.add_parser("meta", help="label-free task set: questions x answer-preserving image edits")
    src = mt.add_mutually_exclusive_group(required=True)
    src.add_argument("--images", help="an image file or a folder of images (any source)")
    src.add_argument("--from-run", help="a PlanProof task set (answers known: validates the check)")
    mt.add_argument("--questions", help="JSONL of questions; default: room count, door count, entrance facing")
    mt.add_argument("--sample", type=int, default=None, help="with --from-run: stratified base questions")
    mt.add_argument("--transforms", nargs="+", default=DEFAULT_TRANSFORMS, choices=sorted(TRANSFORMS))
    mt.add_argument("--no-north-up", action="store_true", help="skip the turn-north-up edit")
    mt.add_argument("--families", nargs="+", default=None, help="with --from-run: only these question families")
    mt.add_argument("--out", default="out/meta")
    mt.set_defaults(fn=cmd_meta)

    ck = sub.add_parser("check", help="prove a model wrong on your own images, no labels needed")
    ck.add_argument("images", help="an image file or a folder of images")
    ck.add_argument("--questions", default=None)
    ck.add_argument("--transforms", nargs="+", default=DEFAULT_TRANSFORMS, choices=sorted(TRANSFORMS))
    ck.add_argument("--provider", choices=["gemini", "openai"], default="gemini")
    ck.add_argument("--model", default="gemini-3.5-flash-lite")
    ck.add_argument("--base-url", default=None)
    ck.add_argument("--rpm", type=float, default=10)
    ck.add_argument("--workers", type=int, default=2)
    ck.add_argument("--out", default="out/check")
    ck.set_defaults(fn=cmd_check)

    au = sub.add_parser("audit", help="recompute every number in README.md and docs/ and check it is stated there")
    au.add_argument("--out", default="out/run200")
    au.add_argument("--meta", nargs="*", default=["out/meta_dir", "out/meta_mix"])
    au.add_argument("--selftest", default="out/selftest.json")
    au.add_argument("--readme", default="README.md")
    au.add_argument("--quick", action="store_true", help="skip regeneration and the test suite")
    au.set_defaults(fn=cmd_audit)

    db = sub.add_parser("dashboard", help="write a self-contained HTML results page")
    db.add_argument("--out", default="out/run")
    db.add_argument("--include", nargs="*", help="label-free sets to add as sections, e.g. out/meta_dir")
    db.set_defaults(fn=cmd_dashboard)

    ui = sub.add_parser("ui", help="local web app: check your own images, browse every result")
    ui.add_argument("--port", type=int, default=8770)
    ui.add_argument("--root", default=".", help="folder holding samples/ and out/")
    ui.add_argument("--no-browser", action="store_true", help="don't open a browser tab")
    ui.set_defaults(fn=cmd_ui)

    lm = sub.add_parser("models", help="list Gemini models available to your key")
    lm.set_defaults(fn=cmd_models)

    dm = sub.add_parser("demo", help="one-command end-to-end run")
    dm.add_argument("--n", type=int, default=50)
    dm.add_argument("--seed", type=int, default=7)
    dm.add_argument("--model", default="gemini-3.5-flash-lite")
    dm.add_argument("--out", default="out/demo")
    dm.set_defaults(fn=cmd_demo)

    rl = sub.add_parser("redlite", help="evaluate through Innodata's redlite harness")
    rl.add_argument("--out", default="out/run")
    rl.add_argument("--provider", choices=["gemini", "prior"], default="gemini")
    rl.add_argument("--model", default="gemini-3.5-flash-lite")
    rl.add_argument("--replay", default=None, help="replay cached replies of an eval tag (no API key)")
    rl.add_argument("--sample", type=int, default=None)
    rl.add_argument("--blind", action="store_true")
    rl.add_argument("--name", default=None)
    rl.set_defaults(fn=cmd_redlite)

    s = sub.add_parser("selftest", help="mutation-test the pixel verifier")
    s.add_argument("--n", type=int, default=60)
    s.add_argument("--seed", type=int, default=11)
    s.add_argument("--out", default="out/selftest.json")
    s.set_defaults(fn=cmd_selftest)

    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
