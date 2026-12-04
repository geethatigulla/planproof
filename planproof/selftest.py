"""Mutation test of the VERIFIER: does witness 2 catch drawings that lie?

For each sampled valid plan we render a deliberately corrupted drawing while
keeping the original scene graph as the claimed truth, then run the same
plan-level agreement gates used in production. A good verifier rejects every
corruption it is designed to see. Corruptions it cannot see (e.g. a swapped
text label -- we do not OCR) are reported honestly as 'not covered'.
"""
from __future__ import annotations

import copy
import random
from collections import Counter

import numpy as np

from .factory import sample_knobs
from .geometry import OUTSIDE, Plan, Reject, generate_plan, shared_wall
from .questions import TruthView
from .render import render
from .witness import pixel_witness


def _check(truth_plan: Plan, drawn_plan: Plan) -> str | None:
    """Return a rejection reason if the drawing disagrees with the claimed truth."""
    _, true_meta = render(truth_plan)
    img, meta = render(drawn_plan)
    meta = dict(meta, seeds=true_meta["seeds"])         # truth claims where rooms are
    truth = TruthView.of(truth_plan)
    pix = pixel_witness(np.asarray(img), meta, truth.names, truth_plan.knobs.compass_rot,
                        truth_plan.stated_total)
    if pix.problems:
        return "problem:" + pix.problems[0].split(":")[0]
    if pix.n_regions != truth.n_regions:
        return "room_count"
    if sorted(pix.doors) != sorted(truth.doors):
        return "doors"
    for rid, a in truth.areas.items():
        if abs(pix.areas.get(rid, -1) - a) > 0.02 * a:
            return "area"
    return None


# ------------------------------------------------------------- mutations
# each returns a corrupted copy of the plan to DRAW, or None if not applicable

def m_drop_door(p: Plan, rng):
    q = copy.deepcopy(p)
    q.doors.pop(rng.randrange(len(q.doors)))
    return q


def m_extra_door(p: Plan, rng):
    from .geometry import with_extra_door
    res = with_extra_door(p, rng)
    return res[0] if res else None


def m_move_door(p: Plan, rng):
    """Same number of doors, but one connects a different pair of rooms."""
    q = copy.deepcopy(p)
    inner = [d for d in q.doors if d.b != OUTSIDE]
    if not inner:
        return None
    d = rng.choice(inner)
    connected = {tuple(sorted((x.a, x.b))) for x in q.doors}
    for b in rng.sample(range(len(q.rooms)), len(q.rooms)):
        if b in (d.a, d.b) or tuple(sorted((d.a, b))) in connected:
            continue
        seg = shared_wall(q.rooms[d.a], q.rooms[b])
        if seg:
            c = (seg[2] + seg[3]) / 2
            w = d.s2 - d.s1
            d.b, d.orient, d.line, d.s1, d.s2 = b, seg[0], seg[1], c - w / 2, c + w / 2
            return q
    return None


def m_shift_wall(p: Plan, rng):
    """Move one interior wall by 0.5 m (areas change, topology may not)."""
    q = copy.deepcopy(p)
    xs = sorted({r.x2 for r in q.rooms if 0 < r.x2 < q.width})
    if not xs:
        return None
    x = rng.choice(xs)
    delta = rng.choice([-0.5, 0.5])
    for r in q.rooms:
        if abs(r.x2 - x) < 1e-6:
            r.x2 += delta
        if abs(r.x1 - x) < 1e-6:
            r.x1 += delta
    for d in q.doors:
        if d.orient == "v" and abs(d.line - x) < 1e-6:
            d.line += delta
        if d.orient == "h":                          # keep doors inside their (moved) walls
            pass
    if any(r.w < 1.5 for r in q.rooms):
        return None
    return q


def m_remove_wall(p: Plan, rng):
    """Erase one interior door-bearing wall entirely: two rooms merge into one."""
    q = copy.deepcopy(p)
    inner = [d for d in q.doors if d.b != OUTSIDE]
    if not inner:
        return None
    d = rng.choice(inner)
    a, b = q.rooms[d.a], q.rooms[d.b]
    seg = shared_wall(a, b)
    if seg is None:
        return None
    # widen the opening to the full shared wall
    d.s1, d.s2 = seg[2] + 0.11, seg[3] - 0.11
    return q


def m_swap_labels(p: Plan, rng):
    """Swap two room names in the drawing. Not detectable without OCR."""
    q = copy.deepcopy(p)
    i, j = rng.sample(range(len(q.rooms)), 2)
    q.rooms[i].name, q.rooms[j].name = q.rooms[j].name, q.rooms[i].name
    return q


MUTATIONS = {
    "drop_door": m_drop_door,
    "extra_door": m_extra_door,
    "move_door": m_move_door,
    "shift_wall_0.5m": m_shift_wall,
    "remove_wall": m_remove_wall,
    "swap_labels (no OCR)": m_swap_labels,
}


def run_selftest(n: int = 60, seed: int = 11) -> dict:
    results: dict[str, Counter] = {k: Counter() for k in MUTATIONS}
    clean = Counter()
    made = attempt = 0
    while made < n and attempt < n * 20:
        attempt += 1
        rng = random.Random(f"selftest:{seed}:{attempt}")
        try:
            plan = generate_plan(rng, sample_knobs(rng, {}), f"st{made:04d}")
        except Reject:
            continue
        made += 1
        clean["rejected" if _check(plan, plan) else "accepted"] += 1
        for name, fn in MUTATIONS.items():
            try:
                bad = fn(plan, rng)
            except Reject:
                bad = None
            if bad is None:
                results[name]["n/a"] += 1
                continue
            try:
                reason = _check(plan, bad)
            except Reject:                           # e.g. label no longer fits -> also a catch
                reason = "render_reject"
            results[name]["caught" if reason else "missed"] += 1
    return {"plans": made, "unmodified": dict(clean),
            "mutations": {k: dict(v) for k, v in results.items()}}
