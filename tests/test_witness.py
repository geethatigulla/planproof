"""The two witnesses (scene graph vs pixels) must agree, and questions must be unambiguous."""
import math
import random

import numpy as np
import pytest
from conftest import SEEDS, built

from planproof.questions import FAMILIES, answers_agree, bearing, rooms
from planproof.render import PX_PER_M, WALL_PX
from planproof.selftest import run_selftest

WITNESS_SEEDS = SEEDS[:12]


@pytest.mark.parametrize("seed", WITNESS_SEEDS)
def test_pixels_recover_rooms_doors_and_areas(seed):
    b = built(seed)
    assert b.pixel.n_regions == b.truth.n_regions
    assert sorted(b.pixel.doors) == sorted(b.truth.doors)
    for rid, a in b.truth.areas.items():
        assert b.pixel.areas[rid] == pytest.approx(a, rel=0.02)


@pytest.mark.parametrize("seed", WITNESS_SEEDS)
@pytest.mark.parametrize("fam", FAMILIES, ids=lambda f: f.name)
def test_every_family_answer_agrees_between_witnesses(seed, fam):
    b = built(seed)
    params = fam.make(random.Random(f"{seed}:{fam.name}"), b.truth)
    if params is None:
        pytest.skip("family has no unambiguous question on this plan")
    assert answers_agree(fam, fam.answer(b.truth, params), fam.answer(b.pixel, params))


@pytest.mark.parametrize("seed", WITNESS_SEEDS)
def test_only_walls_are_pure_black(seed):
    """Rendering contract the pixel witness relies on: labels and symbols never use pure black."""
    b = built(seed)
    arr = np.asarray(b.clean.convert("L"))
    black = (arr < 20).sum()
    p = b.plan
    perim = sum(2 * (r.w + r.h) for r in p.rooms) / 2 + (p.width + p.height)   # shared walls counted once
    expect = perim * PX_PER_M * WALL_PX
    assert 0.6 * expect < black < 1.3 * expect


@pytest.mark.parametrize("seed", WITNESS_SEEDS)
def test_model_copy_differs_only_when_degraded(seed):
    b = built(seed)
    same = np.array_equal(np.asarray(b.clean), np.asarray(b.model_img))
    assert same == (b.plan.knobs.degrade == 0)


@pytest.mark.parametrize("seed", WITNESS_SEEDS)
def test_direction_questions_are_far_from_sector_edges(seed):
    b = built(seed)
    fam = next(f for f in FAMILIES if f.name == "direction")
    for i in range(5):
        p = fam.make(random.Random(f"dir:{seed}:{i}"), b.truth)
        if p is None:
            continue
        brg = bearing(b.truth, p["a"], p["b"])
        off = abs(((brg + 22.5) % 45) - 22.5)
        assert off <= 12.0 + 1e-9
        (ax, ay), (bx, by) = b.truth.centroids[p["a"]], b.truth.centroids[p["b"]]
        assert math.hypot(ax - bx, ay - by) >= 2.5


@pytest.mark.parametrize("seed", WITNESS_SEEDS)
def test_largest_smallest_questions_have_a_clear_winner(seed):
    b = built(seed)
    fam = next(f for f in FAMILIES if f.name == "extreme_room")
    for i in range(4):
        p = fam.make(random.Random(f"ext:{seed}:{i}"), b.truth)
        if p is None:
            continue
        vals = sorted((b.truth.areas[r] for r in rooms(b.truth)), reverse=p["which"] == "largest")
        assert abs(vals[0] - vals[1]) / max(vals[0], vals[1]) >= 0.12


def test_bearing_rotates_with_the_north_arrow():
    b = built(0)
    a, c = rooms(b.truth)[:2]
    base = bearing(b.truth, a, c)
    for rot in (90, 180, 270):
        v = type(b.truth)(**{**b.truth.__dict__, "compass_rot": (b.truth.compass_rot + rot) % 360})
        assert bearing(v, a, c) == pytest.approx((base - rot) % 360)


@pytest.fixture(scope="module")
def selftest_result():
    return run_selftest(n=10, seed=5)


@pytest.mark.parametrize("mutation", ["drop_door", "extra_door", "move_door", "shift_wall_0.5m", "remove_wall"])
def test_pixel_witness_catches_corrupted_drawings(selftest_result, mutation):
    r = selftest_result["mutations"][mutation]
    assert r.get("missed", 0) == 0
    assert r.get("caught", 0) + r.get("n/a", 0) == 10


def test_unmodified_drawings_are_accepted(selftest_result):
    assert selftest_result["unmodified"].get("accepted") == 10


def test_label_swap_is_a_documented_blind_spot(selftest_result):
    """No OCR: swapping two labels is NOT caught. This test pins the limitation the README states."""
    assert selftest_result["mutations"]["swap_labels (no OCR)"].get("caught", 0) == 0
