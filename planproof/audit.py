"""`python -m planproof audit`: recompute every headline number and check the README states it.

Each claim is recomputed from the saved task sets, model replies and self-test,
then looked up in README.md as an exact string. A claim fails if the number
moved (data changed) or the README says something else (text edited by hand).
"""
from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from .report import build_report


@dataclass
class Claim:
    what: str
    value: str             # recomputed now
    readme: str            # the exact text the README must contain
    ok: bool
    note: str = ""


def _pct(x, d=1):
    return f"{100 * x:.{d}f}%"


def _main_tags(models):
    img = sorted((m["overall"]["n"], t) for t, m in models.items() if not m["blind"] and not t.startswith("prior"))
    main = img[-1][1] if img else None
    return main, (f"{main}-blind" if main and f"{main}-blind" in models else None), \
        next((t for t in models if t.startswith("prior")), None)


def collect(run: Path, metas: list[Path], selftest: Path | None, readme: str, quick: bool) -> list[Claim]:
    claims: list[Claim] = []

    def add(what, value, readme_text=None, ok=None, note=""):
        text = readme_text if readme_text is not None else value
        claims.append(Claim(what, value, text, (text in readme) if ok is None else (ok and text in readme), note))

    man = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    add("task count", str(man["counts"]["tasks"]), f"{man['counts']['tasks']} questions")
    add("image count", str(man["counts"]["images"]), f"{man['counts']['images']} images")

    if not quick:
        from .cli import main
        rc = main(["verify", "--out", str(run)])
        n = len(man["image_sha256"])
        add("repeatability (regenerate + compare hashes)", "PASS" if rc == 0 else "FAIL",
            f"{n}/{n} images and tasks identical", ok=rc == 0)

    if selftest and selftest.exists():
        st = json.loads(selftest.read_text(encoding="utf-8"))
        struct = [v for k, v in st["mutations"].items() if "label" not in k]
        caught = sum(v.get("caught", 0) for v in struct)
        tried = caught + sum(v.get("missed", 0) for v in struct)
        add("structural corruptions caught", f"{caught}/{tried}", f"({caught}/{tried})")
        add("untouched drawings accepted", f"{st['unmodified'].get('accepted', 0)}/{st['plans']}",
            f"{st['unmodified'].get('accepted', 0)}/{st['plans']} untouched drawings accepted")

    rep = build_report(run)
    models = rep["models"]
    main_tag, blind_tag, prior_tag = _main_tags(models)
    if prior_tag:
        add("most-common-answer baseline", _pct(models[prior_tag]["overall"]["acc"]))
    if main_tag:
        m = models[main_tag]
        add(f"{main_tag} accuracy with image", _pct(m["overall"]["acc"]))
        if blind_tag:
            add(f"{main_tag} accuracy without image", _pct(models[blind_tag]["overall"]["acc"]))
        rot = m["curves"].get("compass_rot (direction tasks)", {})
        up = rot.get("0")
        turned = [rot[k] for k in ("90", "180", "270") if k in rot]
        if up:
            add("direction accuracy, arrow up", _pct(up["acc"], 0))
        if turned:
            right = round(sum(t["acc"] * t["n"] for t in turned))
            n = sum(t["n"] for t in turned)
            add("direction right with arrow turned", f"{right}/{n}")
        dims = m["curves"].get("show_dims (area tasks)", {})
        if "True" in dims and "False" in dims:
            add("area questions, sizes printed", _pct(dims["True"]["acc"], 0))
            add("area questions, scale bar only", _pct(dims["False"]["acc"], 0))
        if m.get("twins"):
            add("twin pairs both right", _pct(m["twins"]["both_correct"], 0))

        try:
            from . import redlite_adapter as ra
            import os
            os.environ["REDLITE_DATA_DIR"] = str(run / "redlite_audit")
            r = ra.run_redlite(run, ra.replay_model(run, main_tag), ids=ra.eval_task_ids(run, main_tag),
                               name="audit")
            ours = m["overall"]["score"]
            add("redlite replay equals our score", f"{r['score_summary']['mean']:.3f}",
                f"{ours:.3f}", ok=abs(r["score_summary"]["mean"] - ours) < 1e-3)
        except SystemExit:
            pass

    for md in metas:
        rep = build_report(md)
        mtag = _main_tags(rep["models"])[0]
        if not mtag or "consistency" not in rep["models"][mtag]:
            continue
        c = rep["models"][mtag]["consistency"]
        add(f"{md.name}: provably wrong without a key", f"{c['provably_wrong']}/{c['judged']}")
        v = c.get("validation")
        if v:
            add(f"{md.name}: real errors caught without a key",
                f"{v['caught_without_key']}/{v['groups_with_a_real_error']}")
            add(f"{md.name}: false alarms", str(v["false_alarms"]), f"{v['false_alarms']} false alarm")
        nu = c.get("north_up_test")
        if nu:
            add(f"{md.name}: right as drawn (arrow turned)", f"{nu['right_as_drawn']}/{nu['n']}")
            add(f"{md.name}: right after turning north-up", f"{nu['right_after_turning_north_up']}/{nu['n']}")
        ta = c.get("turn_away_test")
        if ta:
            add(f"{md.name}: right north-up", f"{ta['right_north_up']}/{ta['n']}")
            add(f"{md.name}: right after turning 90", f"{ta['right_after_turning_90']}/{ta['n']}")

    if not quick:
        r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                           capture_output=True, text=True, cwd=Path(__file__).resolve().parents[1])
        last = (r.stdout.strip().splitlines() or [""])[-1]
        import re
        mm = re.search(r"(\d+) passed", last)
        passed = mm.group(1) if mm else "0"
        add("test suite", f"{passed} passed", f"{passed} tests pass", ok=r.returncode == 0, note=last)
    return claims


def run_audit(run: Path, metas: list[Path], selftest: Path | None, readme_path: Path, quick=False) -> int:
    readme_path = Path(readme_path)
    pages = [readme_path] + sorted((readme_path.parent / "docs").glob("*.md"))
    readme = "\n".join(p.read_text(encoding="utf-8") for p in pages)   # claims may live in README or docs/
    claims = collect(run, metas, selftest, readme, quick)
    w = max(len(c.what) for c in claims)
    print(f"\n{'claim':<{w}}  {'recomputed':>12}  README + docs/")
    for c in claims:
        print(f"{c.what:<{w}}  {c.value:>12}  {'PASS' if c.ok else 'FAIL  (expected text: ' + repr(c.readme) + ')'}")
    bad = [c for c in claims if not c.ok]
    print(f"\n{len(claims) - len(bad)}/{len(claims)} claims PASS")
    return 1 if bad else 0
