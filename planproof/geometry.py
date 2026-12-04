"""Scene-graph generator for floor plans.

A plan is a set of axis-aligned rectangular rooms that exactly tile an outer
footprint, plus doors (between two rooms, or a room and the outside) and
windows (on exterior walls). Every quantity a question asks about is derived
from this scene graph -- the image is rendered *from* it, never the reverse.

Coordinates are in metres. x grows to the right, y grows downward (image
convention). "North" is image-up when the compass rotation is 0.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field, asdict
from typing import Optional

GRID = 0.5            # all room edges snap to a 0.5 m grid
MIN_DIM = 2.0         # minimum room side (m)
DOOR_W = 0.8          # door opening width (m)
DOOR_MARGIN = 0.3     # min distance from a door to the end of its wall segment
MIN_DOOR_SEG = DOOR_W + 2 * DOOR_MARGIN + 0.1
MAX_ASPECT = 3.2
OUTSIDE = -1

LEAF_TYPES = ("Bathroom", "Store")   # rooms that only ever get one door
ENTRANCE_TYPES = ("Living Room", "Dining", "Kitchen")

# room-type recipe by room count (beyond the first 'n' entries are unused)
TYPE_RECIPE = [
    "Living Room", "Kitchen", "Bedroom", "Bathroom", "Bedroom",
    "Dining", "Bedroom", "Bathroom", "Study", "Store", "Bedroom", "Utility",
]

ABBREV = {
    "Living Room": "LIV", "Kitchen": "KIT", "Bedroom": "BR", "Bathroom": "BATH",
    "Dining": "DIN", "Study": "STD", "Store": "STR", "Utility": "UTL",
}


class Reject(Exception):
    """Raised when a candidate plan fails a generation gate."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class Room:
    id: int
    name: str
    kind: str
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def w(self) -> float:
        return self.x2 - self.x1

    @property
    def h(self) -> float:
        return self.y2 - self.y1

    @property
    def area(self) -> float:
        return self.w * self.h

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2

    @property
    def cy(self) -> float:
        return (self.y1 + self.y2) / 2


@dataclass
class Door:
    id: int
    a: int                 # room id
    b: int                 # room id or OUTSIDE
    orient: str            # 'v' = on a vertical wall (x = line), 'h' = horizontal wall (y = line)
    line: float
    s1: float              # extent along the wall
    s2: float
    swing_into: int        # room id the leaf swings into


@dataclass
class Window:
    room: int
    orient: str
    line: float
    s1: float
    s2: float


@dataclass
class Knobs:
    n_rooms: int = 5
    show_dims: bool = True       # print "3.5 x 4.0 m" under each room name
    abbrev: bool = False         # use abbreviations (with legend)
    compass_rot: int = 0         # clockwise rotation of the north arrow, degrees
    degrade: int = 0             # 0..3 image degradation applied to the model's copy
    extra_doors: int = 1         # loops in the door graph

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Plan:
    plan_id: str
    width: float
    height: float
    rooms: list[Room]
    doors: list[Door]
    windows: list[Window]
    knobs: Knobs
    stated_total: float
    stated_correct: bool
    variant: str = "base"        # 'base' or a twin variant name

    # ---- convenience -------------------------------------------------
    def room(self, rid: int) -> Room:
        return self.rooms[rid]

    def label(self, rid: int) -> str:
        if rid == OUTSIDE:
            return "Outside"
        return self.rooms[rid].name

    @property
    def true_total(self) -> float:
        return sum(r.area for r in self.rooms)

    def signature(self) -> tuple:
        """Structure fingerprint used for de-duplication."""
        rooms = tuple(sorted((r.kind, round(r.w, 1), round(r.h, 1)) for r in self.rooms))
        doors = tuple(sorted(tuple(sorted((self.label(d.a), self.label(d.b)))) for d in self.doors))
        return (round(self.width, 1), round(self.height, 1), rooms, doors)

    def to_dict(self) -> dict:
        return {
            "plan_id": self.plan_id,
            "variant": self.variant,
            "width": self.width,
            "height": self.height,
            "knobs": self.knobs.to_dict(),
            "stated_total": self.stated_total,
            "stated_correct": self.stated_correct,
            "rooms": [asdict(r) | {"area": r.area} for r in self.rooms],
            "doors": [asdict(d) for d in self.doors],
            "windows": [asdict(w) for w in self.windows],
        }


# ----------------------------------------------------------------------
# generation
# ----------------------------------------------------------------------

def _snap(v: float, step: float = GRID) -> float:
    return round(round(v / step) * step, 4)


def _split(rng: random.Random, W: float, H: float, n: int) -> list[tuple]:
    """Binary space partition of the footprint into n rectangles."""
    rects = [(0.0, 0.0, W, H)]
    guard = 0
    while len(rects) < n:
        guard += 1
        if guard > 400:
            raise Reject("split_failed")
        cands = [r for r in rects if max(r[2] - r[0], r[3] - r[1]) >= 2 * MIN_DIM]
        if not cands:
            raise Reject("split_failed")
        area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
        r = max(cands, key=area) if rng.random() < 0.65 else rng.choice(cands)
        w, h = r[2] - r[0], r[3] - r[1]
        vertical = w > h if abs(w - h) > 1e-9 else rng.random() < 0.5
        if vertical and w < 2 * MIN_DIM:
            vertical = False
        if not vertical and h < 2 * MIN_DIM:
            vertical = True
        length = w if vertical else h
        steps = int(round((length - 2 * MIN_DIM) / GRID))
        cut = (r[0] if vertical else r[1]) + MIN_DIM + rng.randint(0, steps) * GRID
        cut = _snap(cut)
        rects.remove(r)
        if vertical:
            rects += [(r[0], r[1], cut, r[3]), (cut, r[1], r[2], r[3])]
        else:
            rects += [(r[0], r[1], r[2], cut), (r[0], cut, r[2], r[3])]
    return rects


def shared_wall(a: Room, b: Room) -> Optional[tuple]:
    """Return (orient, line, s1, s2) of the wall a and b share, if long enough for a door."""
    eps = 1e-6
    for ax, bx in ((a.x2, b.x1), (a.x1, b.x2)):
        if abs(ax - bx) < eps:
            s1, s2 = max(a.y1, b.y1), min(a.y2, b.y2)
            if s2 - s1 >= MIN_DOOR_SEG:
                return ("v", ax, s1, s2)
    for ay, by in ((a.y2, b.y1), (a.y1, b.y2)):
        if abs(ay - by) < eps:
            s1, s2 = max(a.x1, b.x1), min(a.x2, b.x2)
            if s2 - s1 >= MIN_DOOR_SEG:
                return ("h", ay, s1, s2)
    return None


def exterior_walls(r: Room, W: float, H: float) -> list[tuple]:
    out = []
    eps = 1e-6
    if r.x1 < eps:
        out.append(("v", 0.0, r.y1, r.y2))
    if abs(r.x2 - W) < eps:
        out.append(("v", W, r.y1, r.y2))
    if r.y1 < eps:
        out.append(("h", 0.0, r.x1, r.x2))
    if abs(r.y2 - H) < eps:
        out.append(("h", H, r.x1, r.x2))
    return out


def _place_on(rng: random.Random, seg: tuple, width: float) -> tuple[float, float]:
    _, _, s1, s2 = seg
    lo = s1 + DOOR_MARGIN + width / 2
    hi = s2 - DOOR_MARGIN - width / 2
    c = _snap(rng.uniform(lo, hi), 0.1)
    c = min(max(c, lo), hi)
    return round(c - width / 2, 4), round(c + width / 2, 4)


def _assign_types(rng: random.Random, rects: list[tuple]) -> list[Room]:
    n = len(rects)
    kinds = TYPE_RECIPE[:n]
    area = lambda r: (r[2] - r[0]) * (r[3] - r[1])
    order = sorted(range(n), key=lambda i: (area(rects[i]), rects[i]))
    assigned: dict[int, str] = {}
    # living = one of the 3 largest; leaf types = random rooms from the smaller half.
    # (Randomised on purpose: if the living room were always the largest, "which room
    # is largest?" could be answered without looking at the image.)
    assigned[rng.choice(order[-min(3, n):])] = "Living Room"
    small = [k for k in kinds if k in LEAF_TYPES]
    pool = [i for i in order[: max(len(small), (n + 1) // 2)] if i not in assigned]
    rng.shuffle(pool)
    for k, idx in zip(small, pool):
        assigned[idx] = k
    rest_kinds = [k for k in kinds if k != "Living Room" and k not in LEAF_TYPES]
    rest_idx = [i for i in range(n) if i not in assigned]
    rng.shuffle(rest_kinds)
    for k, idx in zip(rest_kinds, rest_idx):
        assigned[idx] = k
    # number repeated kinds by reading order (top-to-bottom, left-to-right)
    rooms = []
    for i, r in enumerate(rects):
        rooms.append(Room(i, assigned[i], assigned[i], *r))
    for kind in set(assigned.values()):
        same = [rm for rm in rooms if rm.kind == kind]
        if len(same) > 1:
            same.sort(key=lambda rm: (round(rm.cy, 2), round(rm.cx, 2)))
            for j, rm in enumerate(same, 1):
                rm.name = f"{kind} {j}"
    return rooms


def generate_plan(rng: random.Random, knobs: Knobs, plan_id: str) -> Plan:
    n = knobs.n_rooms
    # footprint grows with room count
    base = 3.2 * n ** 0.5 + 3.0
    W = _snap(rng.uniform(base, base * 1.45))
    H = _snap(rng.uniform(base * 0.75, base * 1.05))
    W, H = max(W, 6.0), max(H, 5.0)

    rects = _split(rng, W, H, n)
    for r in rects:
        w, h = r[2] - r[0], r[3] - r[1]
        if max(w, h) / min(w, h) > MAX_ASPECT:
            raise Reject("bad_aspect")
    rooms = _assign_types(rng, rects)

    # adjacency graph (only walls long enough to host a door)
    adj: dict[int, dict[int, tuple]] = {r.id: {} for r in rooms}
    for i, a in enumerate(rooms):
        for b in rooms[i + 1:]:
            seg = shared_wall(a, b)
            if seg:
                adj[a.id][b.id] = seg
                adj[b.id][a.id] = seg

    living = next(r.id for r in rooms if r.kind == "Living Room")
    doors: list[Door] = []

    def add_door(a: int, b: int, seg: tuple, swing: int):
        s1, s2 = _place_on(rng, seg, DOOR_W)
        doors.append(Door(len(doors), a, b, seg[0], seg[1], s1, s2, swing))

    # randomized spanning tree from the living room; leaf types are never expanded
    visited = {living}
    frontier = [living]
    while frontier:
        cur = frontier.pop(rng.randrange(len(frontier)))
        nbrs = sorted(adj[cur])
        rng.shuffle(nbrs)
        for nb in nbrs:
            if nb in visited:
                continue
            visited.add(nb)
            add_door(cur, nb, adj[cur][nb], swing=nb)
            if rooms[nb].kind not in LEAF_TYPES:
                frontier.append(nb)
    if len(visited) < n:
        raise Reject("unreachable_room")

    # extra doors create loops (more interesting path questions)
    connected = {tuple(sorted((d.a, d.b))) for d in doors}
    extra = [
        (a, b) for a in adj for b in adj[a]
        if a < b and (a, b) not in connected
        and rooms[a].kind not in LEAF_TYPES and rooms[b].kind not in LEAF_TYPES
    ]
    rng.shuffle(extra)
    for a, b in extra[: knobs.extra_doors]:
        add_door(a, b, adj[a][b], swing=b)

    # main entrance
    ext_ok = lambda r: [s for s in exterior_walls(r, W, H) if s[3] - s[2] >= MIN_DOOR_SEG]
    # realistic entrances open into a living, dining or kitchen space
    cands = [r for r in rooms if r.kind in ENTRANCE_TYPES and ext_ok(r)]
    if not cands:
        raise Reject("no_entrance")
    ent_room = rng.choice(cands)
    ent_seg = rng.choice(ext_ok(ent_room))
    s1, s2 = _place_on(rng, ent_seg, DOOR_W + 0.2)
    doors.append(Door(len(doors), ent_room.id, OUTSIDE, ent_seg[0], ent_seg[1], s1, s2, ent_room.id))

    # windows on exterior walls (not overlapping the entrance)
    windows: list[Window] = []
    ent = doors[-1]
    for r in rooms:
        if r.kind == "Store" or rng.random() > 0.75:
            continue
        segs = [s for s in exterior_walls(r, W, H) if s[3] - s[2] >= 2.2]
        rng.shuffle(segs)
        for seg in segs:
            wl = _snap(rng.uniform(1.2, min(2.0, seg[3] - seg[2] - 0.9)), 0.1)
            wl = max(wl, 1.2)
            a, b = _place_on(rng, seg, wl)
            same_wall = seg[0] == ent.orient and abs(seg[1] - ent.line) < 1e-6
            if same_wall and not (b + 0.3 <= ent.s1 or a - 0.3 >= ent.s2):
                continue
            windows.append(Window(r.id, seg[0], seg[1], a, b))
            break

    # the printed total is wrong on half the plans, so "yes" is not a free answer
    true_total = sum(r.area for r in rooms)
    correct = rng.random() < 0.5
    return Plan(
        plan_id=plan_id, width=W, height=H, rooms=rooms, doors=doors,
        windows=windows, knobs=knobs,
        stated_total=round(true_total, 1) if correct else wrong_total(true_total, rng),
        stated_correct=correct,
    )


def wrong_total(true_total: float, rng: random.Random) -> float:
    factor = rng.choice([-1, 1]) * rng.uniform(0.15, 0.30)
    return round(true_total * (1 + factor), 1)


def with_wrong_total(plan: Plan, rng: random.Random) -> Plan:
    """Counterfactual twin: identical drawing, stated total flipped (correct <-> wrong by 15-30%)."""
    import copy

    twin = copy.deepcopy(plan)
    if plan.stated_correct:
        twin.stated_total = wrong_total(plan.true_total, rng)
        twin.stated_correct = False
    else:
        twin.stated_total = round(plan.true_total, 1)
        twin.stated_correct = True
    twin.variant = "flipped_total"
    twin.plan_id = plan.plan_id + "_t"
    return twin


def with_extra_door(plan: Plan, rng: random.Random) -> Optional[tuple[Plan, int, int]]:
    """Counterfactual twin: identical plan plus one new door between two adjacent rooms."""
    import copy

    connected = {tuple(sorted((d.a, d.b))) for d in plan.doors}
    cands = []
    for i, a in enumerate(plan.rooms):
        for b in plan.rooms[i + 1:]:
            if a.kind in LEAF_TYPES or b.kind in LEAF_TYPES:
                continue
            if (a.id, b.id) in connected:
                continue
            seg = shared_wall(a, b)
            if seg:
                cands.append((a.id, b.id, seg))
    if not cands:
        return None
    a, b, seg = rng.choice(cands)
    twin = copy.deepcopy(plan)
    s1, s2 = _place_on(rng, seg, DOOR_W)
    twin.doors.append(Door(len(twin.doors), a, b, seg[0], seg[1], s1, s2, b))
    twin.variant = "extra_door"
    twin.plan_id = plan.plan_id + "_d"
    return twin, a, b
