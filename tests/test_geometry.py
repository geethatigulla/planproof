"""Properties every generated floor plan must have (checked on 20 seeds)."""
import random

import pytest
from conftest import SEEDS, make_plan

from planproof.geometry import (DOOR_W, ENTRANCE_TYPES, GRID, LEAF_TYPES, MAX_ASPECT, OUTSIDE, shared_wall,
                                with_extra_door, with_wrong_total)
from planproof.questions import TruthView, doors_from_outside, rooms


@pytest.mark.parametrize("seed", SEEDS)
def test_rooms_tile_the_footprint_without_overlap(seed):
    p = make_plan(seed)
    assert abs(sum(r.area for r in p.rooms) - p.width * p.height) < 1e-6
    for i, a in enumerate(p.rooms):
        assert 0 <= a.x1 < a.x2 <= p.width + 1e-9 and 0 <= a.y1 < a.y2 <= p.height + 1e-9
        for b in p.rooms[i + 1:]:
            ox = min(a.x2, b.x2) - max(a.x1, b.x1)
            oy = min(a.y2, b.y2) - max(a.y1, b.y1)
            assert not (ox > 1e-9 and oy > 1e-9), (a.name, b.name)


@pytest.mark.parametrize("seed", SEEDS)
def test_rooms_are_on_grid_and_not_stretched(seed):
    p = make_plan(seed)
    for r in p.rooms:
        for v in (r.x1, r.y1, r.x2, r.y2):
            assert abs(v / GRID - round(v / GRID)) < 1e-6
        assert max(r.w, r.h) / min(r.w, r.h) <= MAX_ASPECT + 1e-9


@pytest.mark.parametrize("seed", SEEDS)
def test_every_room_reachable_and_single_entrance(seed):
    p = make_plan(seed)
    v = TruthView.of(p)
    entrances = [d for d in p.doors if d.b == OUTSIDE]
    assert len(entrances) == 1
    assert p.rooms[entrances[0].a].kind in ENTRANCE_TYPES
    for r in rooms(v):
        assert doors_from_outside(v, r) is not None


@pytest.mark.parametrize("seed", SEEDS)
def test_doors_sit_inside_a_shared_wall(seed):
    p = make_plan(seed)
    for d in p.doors:
        width = d.s2 - d.s1
        if d.b == OUTSIDE:
            assert width == pytest.approx(DOOR_W + 0.2, abs=1e-6)
            continue
        assert width == pytest.approx(DOOR_W, abs=1e-6)
        seg = shared_wall(p.rooms[d.a], p.rooms[d.b])
        assert seg is not None
        orient, line, s1, s2 = seg
        assert (d.orient, d.line) == (orient, line)
        assert s1 - 1e-9 <= d.s1 and d.s2 <= s2 + 1e-9


@pytest.mark.parametrize("seed", SEEDS)
def test_room_types_are_realistic(seed):
    p = make_plan(seed)
    living = [r for r in p.rooms if r.kind == "Living Room"]
    assert len(living) == 1
    top3 = sorted(p.rooms, key=lambda r: -r.area)[:3]
    assert living[0] in top3
    assert len({r.name for r in p.rooms}) == len(p.rooms)
    for r in p.rooms:
        if r.kind in LEAF_TYPES:
            assert sum(r.id in (d.a, d.b) for d in p.doors) == 1, r.name


@pytest.mark.parametrize("seed", SEEDS)
def test_stated_total_is_right_or_clearly_wrong(seed):
    p = make_plan(seed)
    err = abs(p.stated_total - p.true_total) / p.true_total
    if p.stated_correct:
        assert err < 0.01
    else:
        assert 0.14 <= err <= 0.31


@pytest.mark.parametrize("seed", SEEDS[:10])
def test_twin_flipped_total_changes_only_the_total(seed):
    p = make_plan(seed)
    t = with_wrong_total(p, random.Random(seed))
    assert t.stated_correct != p.stated_correct
    assert t.rooms == p.rooms and t.doors == p.doors and t.windows == p.windows


@pytest.mark.parametrize("seed", SEEDS[:10])
def test_twin_extra_door_adds_exactly_one_door(seed):
    p = make_plan(seed)
    res = with_extra_door(p, random.Random(seed))
    if res is None:
        pytest.skip("no free wall for an extra door")
    t, a, b = res
    assert len(t.doors) == len(p.doors) + 1
    assert t.rooms == p.rooms
    new = t.doors[-1]
    assert {new.a, new.b} == {a, b}
    assert p.rooms[a].kind not in LEAF_TYPES and p.rooms[b].kind not in LEAF_TYPES
