"""Aggregate model results into findings: where do vision models succeed or fail?"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .evaluate import load_tasks
from .grading import score


def _load_evals(run_dir: Path) -> dict[str, dict]:
    evals = {}
    root = run_dir / "evals"
    if not root.exists():
        return evals
    for d in sorted(root.iterdir()):
        meta_p, resp_p = d / "meta.json", d / "responses.jsonl"
        if not (meta_p.exists() and resp_p.exists()):
            continue
        meta = json.loads(meta_p.read_text(encoding="utf-8"))
        res = {}
        for line in resp_p.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            if r.get("error") is None:
                res[r["id"]] = r                    # last successful reply wins
        ids = [i for i in meta["task_ids"] if i in res]
        evals[d.name] = {"meta": meta, "res": {i: res[i] for i in ids}}
    return evals


def _acc(rows):
    if not rows:
        return None
    return {"n": len(rows),
            "acc": round(sum(r["correct"] for r in rows) / len(rows), 4),
            "score": round(sum(r["score"] for r in rows) / len(rows), 4)}


def _bucket_rooms(n):
    return "3-4" if n <= 4 else "5-6" if n <= 6 else "7-8" if n <= 8 else "9-10"


def build_report(run_dir: Path) -> dict:
    run_dir = Path(run_dir)
    tasks = {t["id"]: t for t in load_tasks(run_dir)}
    evals = _load_evals(run_dir)
    out = {"models": {}}

    for tag, ev in evals.items():
        rows = []
        for tid, r in ev["res"].items():
            t = tasks[tid]
            r = {**r, **score(t, r["reply"])}          # always re-grade with the current grader
            rows.append({**r, "family": t["family"], "skill": t["skill"], "tier": t["tier"],
                         "knobs": t["knobs"], "twin_group": t.get("twin_group"), "task": t})
        meta_groups = any(r["task"].get("meta_group") for r in rows)
        if meta_groups:
            from .metamorphic import consistency
            cons = consistency({r["id"]: r["task"] for r in rows}, {r["id"]: r["reply"] for r in rows})
        rows = [r for r in rows if r["correct"] is not None]   # accuracy needs an answer key
        if meta_groups:
            rows = [r for r in rows if r["task"].get("transform") == "orig"] or rows
        m = {"overall": _acc(rows) or {"n": 0, "acc": 0.0, "score": 0.0}, "blind": ev["meta"]["blind"]}
        if meta_groups:
            m["consistency"] = {k: v for k, v in cons.items() if k != "rows"}
            m["consistency_rows"] = cons["rows"]
        for dim in ("family", "skill", "tier"):
            g = defaultdict(list)
            for r in rows:
                g[r[dim]].append(r)
            m[f"by_{dim}"] = {k: _acc(v) for k, v in sorted(g.items())}

        # breaking-point curves over difficulty knobs
        curves = {}
        def kn(r, k):
            return r["knobs"].get(k)

        knob_fns = {
            "n_rooms": lambda r: None if kn(r, "n_rooms") is None else _bucket_rooms(kn(r, "n_rooms")),
            "degrade": lambda r: None if kn(r, "degrade") is None else str(kn(r, "degrade")),
            "show_dims (area tasks)": lambda r: (str(kn(r, "show_dims")) if kn(r, "show_dims") is not None and
                                                 r["family"] in ("room_area", "extreme_room", "area_audit") else None),
            "compass_rot (direction tasks)": lambda r: (str(kn(r, "compass_rot")) if kn(r, "compass_rot") is not None
                                                        and r["family"] == "direction" else None),
            "abbrev": lambda r: None if kn(r, "abbrev") is None else str(kn(r, "abbrev")),
        }
        for name, fn in knob_fns.items():
            g = defaultdict(list)
            for r in rows:
                k = fn(r)
                if k is not None:
                    g[k].append(r)
            curves[name] = {k: _acc(v) for k, v in sorted(g.items())}
        m["curves"] = curves

        # minimal-pair consistency
        pairs = defaultdict(list)
        for r in rows:
            if r["twin_group"]:
                pairs[r["twin_group"]].append(r)
        full = [v for v in pairs.values() if len(v) == 2]
        if full:
            m["twins"] = {
                "pairs": len(full),
                "both_correct": round(sum(all(x["correct"] for x in v) for v in full) / len(full), 4),
                "one_correct": round(sum(sum(x["correct"] for x in v) == 1 for v in full) / len(full), 4),
                "same_reply_both": round(sum(v[0].get("parsed") == v[1].get("parsed") for v in full) / len(full), 4),
            }

        # failure examples (first 2 per family)
        ex = defaultdict(list)
        for r in rows:
            if not r["correct"] and len(ex[r["family"]]) < 2:
                t = r["task"]
                ex[r["family"]].append({"id": t["id"], "image": t["image"], "question": t["question"],
                                        "gold": t["answer"], "reply": (r["reply"] or "")[:200]})
        m["failure_examples"] = dict(ex)
        out["models"][tag] = m

    # modality-neglect gap: image accuracy minus blind accuracy, per family
    gaps = {}
    for tag, m in out["models"].items():
        if m["blind"]:
            continue
        btag = tag + "-blind"
        if btag in out["models"]:
            b = out["models"][btag]
            gaps[tag] = {f: round(m["by_family"][f]["acc"] - b["by_family"][f]["acc"], 4)
                         for f in m["by_family"] if f in b["by_family"]}
    out["image_minus_blind"] = gaps
    return out


def _pct(x):
    return "-" if x is None else f"{100 * x['acc']:.0f}%"


def write_markdown(rep: dict, run_dir: Path) -> Path:
    run_dir = Path(run_dir)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    tags = list(rep["models"])
    L = ["# PlanProof results", ""]
    seed = manifest["config"].get("seed")
    L += [f"Task set: `{run_dir.as_posix()}` - {manifest['counts']['tasks']} tasks on "
          f"{manifest['counts']['images']} images" + (f" (seed {seed})." if seed is not None else
                                                      " (label-free edited copies).") , ""]

    L += ["## Accuracy by model", "", "| model | n | accuracy | mean score |", "|---|---|---|---|"]
    for t in tags:
        o = rep["models"][t]["overall"]
        L.append(f"| {t} | {o['n']} | {100 * o['acc']:.1f}% | {o['score']:.3f} |")

    fams = sorted({f for t in tags for f in rep["models"][t]["by_family"]})
    L += ["", "## Accuracy by question family", "", "| family | " + " | ".join(tags) + " |",
          "|---|" + "---|" * len(tags)]
    for f in fams:
        L.append(f"| {f} | " + " | ".join(_pct(rep["models"][t]["by_family"].get(f)) for t in tags) + " |")

    L += ["", "## Accuracy by difficulty tier", "", "| tier | " + " | ".join(tags) + " |",
          "|---|" + "---|" * len(tags)]
    for tier in ("easy", "medium", "hard"):
        L.append(f"| {tier} | " + " | ".join(_pct(rep["models"][t]["by_tier"].get(tier)) for t in tags) + " |")

    L += ["", "## Breaking-point curves (accuracy as each difficulty knob rises)", ""]
    for t in tags:
        if rep["models"][t]["blind"]:
            continue
        L += [f"### {t}", ""]
        for knob, vals in rep["models"][t]["curves"].items():
            cells = ", ".join(f"{k}: {_pct(v)} (n={v['n']})" for k, v in vals.items())
            L.append(f"- **{knob}** - {cells}")
        L.append("")

    if rep["image_minus_blind"]:
        L += ["## Does the model actually look? (accuracy with image minus without)", "",
              "| family | " + " | ".join(rep["image_minus_blind"]) + " |",
              "|---|" + "---|" * len(rep["image_minus_blind"])]
        for f in fams:
            L.append(f"| {f} | " + " | ".join(
                f"{100 * g[f]:+.0f} pts" if f in g else "-" for g in rep["image_minus_blind"].values()) + " |")
        L.append("")

    tw = [(t, rep["models"][t]["twins"]) for t in tags if "twins" in rep["models"][t]]
    if tw:
        L += ["## Minimal pairs (one door added, or a wrong total printed)", "",
              "| model | pairs | both right | only one right | same answer to both |", "|---|---|---|---|---|"]
        for t, v in tw:
            L.append(f"| {t} | {v['pairs']} | {100 * v['both_correct']:.0f}% | "
                     f"{100 * v['one_correct']:.0f}% | {100 * v['same_reply_both']:.0f}% |")
        L.append("")

    cs = [(t, rep["models"][t]["consistency"]) for t in tags if "consistency" in rep["models"][t]]
    if cs:
        L += ["## Label-free check (same question, edited copies of the image)", "",
              "Each edit (turning the whole sheet, a white border, JPEG) cannot change the true answer. "
              "If the model's answer changes, it is provably wrong at least once - no answer key needed.", "",
              "| model | questions judged | provably wrong | unparsed |", "|---|---|---|---|"]
        for t, c in cs:
            L.append(f"| {t} | {c['judged']} | {c['provably_wrong']} "
                     f"({100 * c['provably_wrong'] / max(c['judged'], 1):.0f}%) | {c['unparsed']} |")
        L.append("")
        for t, c in cs:
            L += [f"### {t}", "", "| edit | answer changed |", "|---|---|"]
            for e, v in c["flip_rate_by_transform"].items():
                L.append(f"| {e} | {v['flipped']}/{v['n']} ({100 * v['flipped'] / max(v['n'], 1):.0f}%) |")
            v = c.get("validation")
            if v:
                L += ["", f"Answer key available for {v['groups_with_key']} questions: the model was wrong on at "
                      f"least one version of {v['groups_with_a_real_error']}; the label-free check caught "
                      f"{v['caught_without_key']} of them "
                      f"({100 * v['caught_without_key'] / max(v['groups_with_a_real_error'], 1):.0f}%), "
                      f"with {v['false_alarms']} false alarms.", "", "| version | accuracy |", "|---|---|"]
                for e, a in v["accuracy_by_transform"].items():
                    L.append(f"| {e} | {a['right']}/{a['n']} ({100 * a['right'] / max(a['n'], 1):.0f}%) |")
            nu = c.get("north_up_test")
            if nu:
                L += ["", f"**North-up test** ({nu['n']} questions on plans whose arrow is turned): "
                      f"{nu['right_as_drawn']} right as drawn, {nu['right_after_turning_north_up']} right after "
                      f"turning the sheet so north points up."]
            ta = c.get("turn_away_test")
            if ta:
                L += ["", f"**Turn-away test** ({ta['n']} direction questions on north-up plans): "
                      f"{ta['right_north_up']} right as drawn, {ta['right_after_turning_90']} right after turning "
                      f"the sheet 90 deg."]
            L.append("")

    L += ["## Example failures", ""]
    for t in tags:
        if rep["models"][t]["blind"]:
            continue
        L += [f"### {t}", ""]
        for f, exs in rep["models"][t]["failure_examples"].items():
            for e in exs[:1]:
                L.append(f"- **{f}** `{e['id']}` - {e['question']}  \n  gold: `{e['gold']}` - model: `{e['reply']}`")
        L.append("")

    p = run_dir / "report.md"
    p.write_text("\n".join(L), encoding="utf-8", newline="\n")
    (run_dir / "results.json").write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8", newline="\n")
    return p
