"""Question families.

Each family has
  * make(rng, view)        -> params dict (or None when no unambiguous target exists)
  * text(params, names)    -> the question shown to the model
  * answer(view, params)   -> the gold answer computed from a *view*

A view is either the TruthView (scene graph = witness 1) or the PixelView
(pixels = witness 2). The same answer() code runs on both, so agreement means
the drawing really shows what the scene graph says.
"""
from __future__ import annotations

import math
import random
from collections import deque
from dataclasses import dataclass, field

from .geometry import LEAF_TYPES, OUTSIDE, Plan

DIRS = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]


@dataclass
class TruthView:
    names: dict[int, str]
    kinds: dict[int, str]
    areas: dict[int, float]
    centroids: dict[int, tuple[float, float]]
    doors: list[tuple[int, int]]
    n_regions: int
    compass_rot: int
    stated_total: float
    problems: list[str] = field(default_factory=list)

    @classmethod
    def of(cls, plan: Plan) -> "TruthView":
        return cls(
            names={r.id: r.name for r in plan.rooms},
            kinds={r.id: r.kind for r in plan.rooms},
            areas={r.id: r.area for r in plan.rooms},
            centroids={r.id: (r.cx, r.cy) for r in plan.rooms},
            doors=[tuple(sorted((d.a, d.b), key=lambda v: (v == OUTSIDE, v))) for d in plan.doors],
            n_regions=len(plan.rooms),
            compass_rot=plan.knobs.compass_rot,
            stated_total=plan.stated_total,
        )


# ---------------------------------------------------------------- helpers

def neighbours(view, rid: int) -> list[int]:
    out = []
    for a, b in view.doors:
        if a == rid:
            out.append(b)
        elif b == rid:
            out.append(a)
    return out


def bearing(view, a: int, b: int) -> float:
    """True compass bearing (deg clockwise from north) of room a as seen from room b."""
    (ax, ay), (bx, by) = view.centroids[a], view.centroids[b]
    dx, dy_up = ax - bx, by - ay
    img_bearing = math.degrees(math.atan2(dx, dy_up)) % 360   # clockwise from image-up
    return (img_bearing - view.compass_rot) % 360


def doors_from_outside(view, target: int) -> int | None:
    dist = {OUTSIDE: 0}
    q = deque([OUTSIDE])
    while q:
        cur = q.popleft()
        for nb in neighbours(view, cur):
            if nb not in dist:
                dist[nb] = dist[cur] + 1
                q.append(nb)
    return dist.get(target)


def rooms(view) -> list[int]:
    return sorted(view.names)


# ---------------------------------------------------------------- families

@dataclass
class Family:
    name: str
    skill: str
    answer_type: str          # int | number | choice | set | yesno | direction
    base_difficulty: int
    make: callable
    text: callable
    answer: callable
    tolerance: float = 0.0    # relative tolerance for 'number'


def _make_room_count(rng, v):
    return {}


def _make_total_doors(rng, v):
    return {}


def _pick_balanced(rng, v, value_of):
    """Pick an answer value uniformly first, then a room with that value.
    Stops 'the answer is usually 1' shortcuts."""
    groups: dict = {}
    for r in rooms(v):
        val = value_of(r)
        if val is not None:
            groups.setdefault(val, []).append(r)
    if not groups:
        return None
    val = rng.choice(sorted(groups))
    return rng.choice(groups[val])


def _make_doors_of_room(rng, v):
    r = _pick_balanced(rng, v, lambda r: len(neighbours(v, r)))
    return {"room": r} if r is not None else None


def _make_connected(rng, v):
    cands = [r for r in rooms(v) if len([n for n in neighbours(v, r) if n != OUTSIDE]) >= 1]
    return {"room": rng.choice(cands)} if cands else None


def _make_area(rng, v):
    return {"room": rng.choice(rooms(v))}


def _make_extreme(rng, v):
    which = rng.choice(["largest", "smallest"])
    vals = sorted((v.areas[r] for r in rooms(v)), reverse=(which == "largest"))
    if len(vals) < 2:
        return None
    first, second = vals[0], vals[1]
    gap = abs(first - second) / max(first, second)
    if gap < 0.12:                       # ambiguity guard: clear winner only
        return None
    return {"which": which}


def _make_path(rng, v):
    r = _pick_balanced(rng, v, lambda r: doors_from_outside(v, r))
    return {"room": r} if r is not None else None


def _make_direction(rng, v):
    pairs = [(a, b) for a in rooms(v) for b in rooms(v) if a != b]
    rng.shuffle(pairs)
    for a, b in pairs:
        (ax, ay), (bx, by) = v.centroids[a], v.centroids[b]
        if math.hypot(ax - bx, ay - by) < 2.5:
            continue
        brg = bearing(v, a, b)
        off = abs(((brg + 22.5) % 45) - 22.5)
        if off <= 12.0:                  # ambiguity guard: well inside one sector
            return {"a": a, "b": b}
    return None


def _make_entrance(rng, v):
    return {}


def _make_audit(rng, v):
    return {}


def _ans_extreme(v, p):
    f = max if p["which"] == "largest" else min
    return v.names[f(rooms(v), key=lambda r: v.areas[r])]


FAMILIES: list[Family] = [
    Family(
        "room_count", "counting", "int", 0, _make_room_count,
        lambda p, n: "How many rooms are shown in this floor plan? Count every enclosed room, including bathrooms and stores.",
        lambda v, p: v.n_regions,
    ),
    Family(
        "total_doors", "counting", "int", 1, _make_total_doors,
        lambda p, n: "How many doors (door openings) are there in this floor plan in total, including the main entrance?",
        lambda v, p: len(v.doors),
    ),
    Family(
        "doors_of_room", "counting", "int", 1, _make_doors_of_room,
        lambda p, n: f"How many doors open into the {n[p['room']]}? Count every door in its walls, including any door to the outside.",
        lambda v, p: len(neighbours(v, p["room"])),
    ),
    Family(
        "connected_rooms", "topology", "set", 1, _make_connected,
        lambda p, n: f"Which rooms can you walk into directly from the {n[p['room']]} through a single door? List every such room (do not include 'outside').",
        lambda v, p: sorted(v.names[r] for r in neighbours(v, p["room"]) if r != OUTSIDE),
    ),
    Family(
        "room_area", "measurement", "number", 1, _make_area,
        lambda p, n: f"What is the floor area of the {n[p['room']]} in square metres, measured to wall centre-lines?",
        lambda v, p: round(v.areas[p["room"]], 2),
        tolerance=0.10,
    ),
    Family(
        "extreme_room", "comparison", "choice", 1, _make_extreme,
        lambda p, n: f"Which room has the {p['which']} floor area?",
        _ans_extreme,
    ),
    Family(
        "door_path", "topology", "int", 2, _make_path,
        lambda p, n: f"Starting outside the home, what is the minimum number of doors you must pass through to reach the {n[p['room']]}? Count the main entrance.",
        lambda v, p: doors_from_outside(v, p["room"]),
    ),
    Family(
        "direction", "spatial", "direction", 2, _make_direction,
        lambda p, n: (f"Using the north arrow, in which compass direction is the {n[p['a']]} from the {n[p['b']]}? "
                      "Answer with one of N, NE, E, SE, S, SW, W, NW."),
        lambda v, p: DIRS[int(((bearing(v, p["a"], p["b"]) + 22.5) % 360) // 45)],
    ),
    Family(
        "entrance_room", "reading", "choice", 0, _make_entrance,
        lambda p, n: "The main entrance door (the only door in an outer wall) opens into which room?",
        lambda v, p: next((v.names[a] for a, b in v.doors if b == OUTSIDE), None),
    ),
    Family(
        "area_audit", "audit", "yesno", 2, _make_audit,
        lambda p, n: ("The header states the sum of all room areas. Using the room sizes shown in the drawing, "
                      "is that stated total correct to within 5%? Answer yes or no."),
        lambda v, p: "yes" if abs(sum(v.areas.values()) - v.stated_total) <= 0.05 * sum(v.areas.values()) else "no",
    ),
]

FAMILY_BY_NAME = {f.name: f for f in FAMILIES}


def answers_agree(fam: Family, a, b) -> bool:
    """Witness agreement test (stricter than the grading tolerance)."""
    if a is None or b is None:
        return False
    if fam.answer_type == "number":
        return abs(a - b) <= 0.02 * max(abs(a), 1e-9)
    return a == b
