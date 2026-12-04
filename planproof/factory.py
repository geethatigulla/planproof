"""The factory: sample knobs -> scene graph -> render -> two witnesses -> gates -> tasks.

Every candidate that fails a gate is counted in the rejection funnel with its
reason, so the validation report can show exactly what was thrown away.
"""
from __future__ import annotations

import hashlib
import json
import random
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from . import __version__
from .geometry import Knobs, Plan, Reject, generate_plan, with_extra_door, with_wrong_total
from .questions import FAMILIES, FAMILY_BY_NAME, TruthView, answers_agree
from .render import degrade, render
from .witness import pixel_witness

ANSWER_FORMAT = {
    "int": "Reply with a single whole number only.",
    "number": "Reply with a single number only (square metres, no units).",
    "choice": "Reply with the room name only, exactly as written on the plan.",
    "set": "Reply with the room names only, separated by commas.",
    "yesno": "Reply with yes or no only.",
    "direction": "Reply with one of N, NE, E, SE, S, SW, W, NW only.",
}


@dataclass
class Config:
    n_plans: int = 50
    seed: int = 7
    q_per_plan: int = 4
    twin_rate: float = 0.25
    fixed: dict = field(default_factory=dict)     # knob overrides, e.g. {"n_rooms": 6}
    max_attempts_factor: int = 20


def sample_knobs(rng: random.Random, fixed: dict) -> Knobs:
    k = Knobs(
        n_rooms=rng.randint(3, 10),
        show_dims=rng.random() < 0.5,
        abbrev=rng.random() < 0.25,
        compass_rot=rng.choice([0, 0, 0, 90, 180, 270]),
        degrade=rng.choice([0, 0, 1, 2, 3]),
        extra_doors=rng.choice([0, 1, 1, 2]),
    )
    for key, val in fixed.items():
        setattr(k, key, val)
    return k


def difficulty(fam_name: str, knobs: Knobs) -> tuple[float, str]:
    fam = FAMILY_BY_NAME[fam_name]
    score = float(fam.base_difficulty)
    score += 1.0 if knobs.n_rooms >= 7 else 0.0
    if not knobs.show_dims and fam_name in ("room_area", "extreme_room", "area_audit"):
        score += 2.0
    score += 0.5 if knobs.abbrev else 0.0
    if knobs.compass_rot and fam_name == "direction":
        score += 1.5
    score += 0.5 * knobs.degrade
    tier = "easy" if score <= 1.5 else "medium" if score <= 3.0 else "hard"
    return score, tier


def pixel_hash(img) -> str:
    arr = np.asarray(img)
    h = hashlib.sha256()
    h.update(str(arr.shape).encode())
    h.update(arr.tobytes())
    return h.hexdigest()


@dataclass
class Built:
    plan: Plan
    clean: object
    model_img: object
    truth: TruthView
    pixel: object


def build(plan: Plan, degrade_seed: str) -> Built:
    """Render + witness 2 + plan-level agreement gates. Raises Reject."""
    clean, meta = render(plan)
    truth = TruthView.of(plan)
    pix = pixel_witness(np.asarray(clean), meta, truth.names, plan.knobs.compass_rot, plan.stated_total)
    if pix.problems:
        raise Reject("witness_" + pix.problems[0].split(":")[0])
    if pix.n_regions != truth.n_regions:
        raise Reject("witness_room_count")
    if sorted(pix.doors) != sorted(truth.doors):
        raise Reject("witness_doors")
    for rid, a in truth.areas.items():
        if abs(pix.areas.get(rid, -1) - a) > 0.02 * a:
            raise Reject("witness_area")
    model_img = degrade(clean, plan.knobs.degrade, random.Random(degrade_seed))
    return Built(plan, clean, model_img, truth, pix)


def make_task(b: Built, fam_name: str, params: dict, task_id: str, twin_group: str | None,
              funnel: Counter) -> dict | None:
    fam = FAMILY_BY_NAME[fam_name]
    w1 = fam.answer(b.truth, params)
    w2 = fam.answer(b.pixel, params)
    if not answers_agree(fam, w1, w2):
        funnel[f"q_witness_disagree:{fam_name}"] += 1
        return None
    score, tier = difficulty(fam_name, b.plan.knobs)
    q = fam.text(params, b.truth.names)
    rec = {
        "id": task_id,
        "plan_id": b.plan.plan_id,
        "image": f"images/{b.plan.plan_id}.png",
        "question": q,
        "answer_format": ANSWER_FORMAT[fam.answer_type],
        "prompt": f"{q}\n{ANSWER_FORMAT[fam.answer_type]}",
        "answer": w1,
        "answer_type": fam.answer_type,
        "tolerance": fam.tolerance,
        "family": fam_name,
        "skill": fam.skill,
        "params": {k: (b.truth.names.get(v, v) if k in ("room", "a", "b") else v) for k, v in params.items()},
        "difficulty": score,
        "tier": tier,
        "knobs": b.plan.knobs.to_dict(),
        "variant": b.plan.variant,
        "twin_group": twin_group,
        "witness": {"scene_graph": w1, "pixels": w2},
    }
    if fam.answer_type in ("choice", "set"):
        rec["choices"] = sorted(b.truth.names.values())
    return rec


def run(cfg: Config, out: Path, log=print) -> dict:
    out = Path(out)
    (out / "images").mkdir(parents=True, exist_ok=True)
    (out / "clean").mkdir(parents=True, exist_ok=True)

    funnel: Counter = Counter()
    fam_use: Counter = Counter()
    seen_sigs: set = set()
    tasks: list[dict] = []
    plans_out: list[dict] = []
    hashes: dict[str, str] = {}

    def save(b: Built):
        b.model_img.save(out / "images" / f"{b.plan.plan_id}.png", optimize=False)
        b.clean.save(out / "clean" / f"{b.plan.plan_id}.png", optimize=False)
        hashes[b.plan.plan_id] = pixel_hash(b.model_img)
        plans_out.append(b.plan.to_dict())

    accepted = 0
    attempt = 0
    while accepted < cfg.n_plans and attempt < cfg.n_plans * cfg.max_attempts_factor:
        attempt += 1
        funnel["candidates"] += 1
        rng = random.Random(f"{cfg.seed}:{attempt}")
        plan_id = f"fp{accepted:05d}"
        knobs = sample_knobs(rng, cfg.fixed)
        try:
            plan = generate_plan(rng, knobs, plan_id)
            sig = plan.signature()
            if sig in seen_sigs:
                raise Reject("duplicate_plan")
            built = build(plan, f"{cfg.seed}:{attempt}:degrade")
        except Reject as e:
            funnel[f"reject:{e.reason}"] += 1
            continue
        seen_sigs.add(sig)
        accepted += 1
        funnel["accepted_plans"] += 1
        save(built)

        # ---- questions: least-used families first, guards may skip a family
        order = sorted(FAMILIES, key=lambda f: (fam_use[f.name], rng.random()))
        made = 0
        asked = set()
        for fam in order:
            if made >= cfg.q_per_plan:
                break
            params = fam.make(rng, built.truth)
            if params is None:
                funnel[f"q_ambiguous:{fam.name}"] += 1
                continue
            key = (fam.name, json.dumps(params, sort_keys=True))
            if key in asked:
                continue
            asked.add(key)
            rec = make_task(built, fam.name, params, f"{plan_id}_q{made}", None, funnel)
            if rec:
                tasks.append(rec)
                fam_use[fam.name] += 1
                made += 1

        # ---- counterfactual twins (minimal pairs)
        if rng.random() < cfg.twin_rate:
            kind = rng.choice(["wrong_total", "extra_door"])
            try:
                if kind == "wrong_total":
                    twin = with_wrong_total(plan, rng)
                    fam_name, params = "area_audit", {}
                else:
                    res = with_extra_door(plan, rng)
                    if res is None:
                        raise Reject("twin_no_candidate")
                    twin, a, _ = res
                    fam_name, params = "doors_of_room", {"room": a}
                tb = build(twin, f"{cfg.seed}:{attempt}:degrade")   # same degradation as base
            except Reject as e:
                funnel[f"twin_reject:{e.reason}"] += 1
            else:
                group = f"{plan_id}_pair"
                key = (fam_name, json.dumps(params, sort_keys=True))
                existing = next((t for t in tasks if t["plan_id"] == plan_id and t["family"] == fam_name
                                 and key in asked), None) if key in asked else None
                base_rec = existing or make_task(built, fam_name, params, f"{plan_id}_p0", group, funnel)
                twin_rec = make_task(tb, fam_name, params, f"{twin.plan_id}_p1", group, funnel)
                if base_rec and twin_rec and base_rec["answer"] != twin_rec["answer"]:
                    save(tb)
                    base_rec["twin_group"] = group
                    if existing is None:
                        tasks.append(base_rec)
                        fam_use[fam_name] += 1
                    tasks.append(twin_rec)
                    fam_use[fam_name] += 1
                    funnel["twin_pairs"] += 1
                else:
                    funnel["twin_reject:answer_unchanged"] += 1

        if accepted % 25 == 0:
            log(f"  {accepted}/{cfg.n_plans} plans, {len(tasks)} tasks")

    funnel["tasks"] = len(tasks)

    # ---- write outputs
    with open(out / "tasks.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for t in tasks:
            fh.write(json.dumps(t, ensure_ascii=False) + "\n")
    with open(out / "plans.jsonl", "w", encoding="utf-8", newline="\n") as fh:
        for p in plans_out:
            fh.write(json.dumps(p, ensure_ascii=False) + "\n")

    tasks_hash = hashlib.sha256((out / "tasks.jsonl").read_bytes()).hexdigest()
    manifest = {
        "planproof_version": __version__,
        "config": {
            "n_plans": cfg.n_plans, "seed": cfg.seed, "q_per_plan": cfg.q_per_plan,
            "twin_rate": cfg.twin_rate, "fixed": cfg.fixed,
        },
        "counts": {
            "plans_accepted": accepted,
            "images": len(hashes),
            "tasks": len(tasks),
            "by_family": dict(Counter(t["family"] for t in tasks)),
            "by_tier": dict(Counter(t["tier"] for t in tasks)),
            "by_skill": dict(Counter(t["skill"] for t in tasks)),
        },
        "funnel": dict(sorted(funnel.items())),
        "tasks_sha256": tasks_hash,
        "image_sha256": hashes,
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8", newline="\n")
    return manifest
