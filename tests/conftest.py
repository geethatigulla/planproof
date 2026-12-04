import random

import pytest

from planproof.factory import Config, build, run, sample_knobs
from planproof.geometry import Reject, generate_plan

SEEDS = list(range(20))


def make_plan(seed: int, fixed: dict | None = None):
    """First plan that passes the generation gates for this seed."""
    for i in range(80):
        rng = random.Random(f"test:{seed}:{i}")
        try:
            return generate_plan(rng, sample_knobs(rng, fixed or {}), f"t{seed}")
        except Reject:
            continue
    raise AssertionError(f"no plan for seed {seed}")


_built_cache: dict = {}


def built(seed: int):
    """Rendered + pixel-witnessed plan (cached across tests)."""
    if seed not in _built_cache:
        _built_cache[seed] = build(make_plan(seed), f"deg:{seed}")
    return _built_cache[seed]


@pytest.fixture(scope="session")
def small_set(tmp_path_factory):
    out = tmp_path_factory.mktemp("set")
    m = run(Config(n_plans=12, seed=21), out, log=lambda *_: None)
    return out, m
