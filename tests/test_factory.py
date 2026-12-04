"""The task set on disk: schema, integrity, balance, repeatability."""
import hashlib
import json
from collections import Counter

import pytest
from PIL import Image

from planproof.cli import main
from planproof.factory import Config, pixel_hash, run
from planproof.questions import FAMILY_BY_NAME, answers_agree

REQUIRED = {"id": str, "plan_id": str, "image": str, "question": str, "answer_format": str, "prompt": str,
            "answer_type": str, "family": str, "skill": str, "difficulty": (int, float), "tier": str,
            "knobs": dict, "variant": str, "witness": dict}
ANSWER_TYPES = {"int": int, "number": float, "choice": str, "set": list, "yesno": str, "direction": str}


def _tasks(out):
    return [json.loads(l) for l in (out / "tasks.jsonl").read_text(encoding="utf-8").splitlines()]


def test_every_task_has_the_required_fields(small_set):
    out, _ = small_set
    for t in _tasks(out):
        for k, typ in REQUIRED.items():
            assert isinstance(t[k], typ), (t["id"], k)
        assert isinstance(t["answer"], ANSWER_TYPES[t["answer_type"]]), t["id"]
        assert t["prompt"] == f"{t['question']}\n{t['answer_format']}"
        assert t["tier"] in ("easy", "medium", "hard")


def test_task_ids_are_unique_and_images_exist(small_set):
    out, _ = small_set
    tasks = _tasks(out)
    assert len({t["id"] for t in tasks}) == len(tasks)
    for t in tasks:
        assert (out / t["image"]).exists()


def test_both_witnesses_recorded_and_agree_on_every_task(small_set):
    out, _ = small_set
    for t in _tasks(out):
        w = t["witness"]
        assert answers_agree(FAMILY_BY_NAME[t["family"]], w["scene_graph"], w["pixels"]), t["id"]
        assert w["scene_graph"] == t["answer"]


def test_manifest_hashes_match_files_on_disk(small_set):
    out, m = small_set
    assert hashlib.sha256((out / "tasks.jsonl").read_bytes()).hexdigest() == m["tasks_sha256"]
    for pid, h in m["image_sha256"].items():
        assert pixel_hash(Image.open(out / "images" / f"{pid}.png").convert("RGB")) == h


def test_manifest_counts_add_up(small_set):
    out, m = small_set
    tasks = _tasks(out)
    assert m["counts"]["tasks"] == len(tasks)
    assert sum(m["counts"]["by_family"].values()) == len(tasks)
    assert sum(m["counts"]["by_tier"].values()) == len(tasks)
    assert m["counts"]["plans_accepted"] == 12


def test_twins_come_in_pairs_with_different_answers(small_set):
    out, _ = small_set
    groups = {}
    for t in _tasks(out):
        if t.get("twin_group"):
            groups.setdefault(t["twin_group"], []).append(t)
    assert groups, "expected at least one twin pair"
    for g, ts in groups.items():
        assert len(ts) == 2, g
        a, b = ts
        assert a["question"] == b["question"] and a["image"] != b["image"]
        assert a["answer"] != b["answer"], g


def test_tiers_follow_difficulty_scores(small_set):
    out, _ = small_set
    for t in _tasks(out):
        d = t["difficulty"]
        assert t["tier"] == ("easy" if d <= 1.5 else "medium" if d <= 3.0 else "hard")


def test_families_are_spread_evenly(small_set):
    out, _ = small_set
    c = Counter(t["family"] for t in _tasks(out) if t["variant"] == "base")
    assert len(c) == len(FAMILY_BY_NAME)
    assert max(c.values()) - min(c.values()) <= 3


def test_answers_are_not_dominated_by_one_value(tmp_path):
    out = tmp_path / "s"
    run(Config(n_plans=80, seed=4), out, log=lambda *_: None)
    tasks = _tasks(out)
    for fam in ("doors_of_room", "door_path", "area_audit", "entrance_room"):
        vals = Counter(json.dumps(t["answer"]) for t in tasks if t["family"] == fam)
        n = sum(vals.values())
        assert vals.most_common(1)[0][1] / n <= 0.7, (fam, vals)


def test_printed_total_is_wrong_about_half_the_time():
    from conftest import make_plan

    correct = sum(make_plan(1000 + i).stated_correct for i in range(300))
    assert 0.40 <= correct / 300 <= 0.60


def test_pinned_knobs_are_respected(tmp_path):
    out = tmp_path / "s"
    run(Config(n_plans=4, seed=2, fixed={"n_rooms": 9, "show_dims": False}), out, log=lambda *_: None)
    for t in _tasks(out):
        assert t["knobs"]["n_rooms"] == 9 and t["knobs"]["show_dims"] is False


def test_different_seeds_give_different_sets(tmp_path):
    a = run(Config(n_plans=4, seed=1), tmp_path / "a", log=lambda *_: None)
    b = run(Config(n_plans=4, seed=2), tmp_path / "b", log=lambda *_: None)
    assert a["tasks_sha256"] != b["tasks_sha256"]


def test_verify_passes_on_untouched_output(small_set):
    out, _ = small_set
    assert main(["verify", "--out", str(out)]) == 0


@pytest.mark.parametrize("tamper", ["image", "tasks"])
def test_verify_fails_when_output_is_edited_by_hand(tmp_path, tamper):
    out = tmp_path / "s"
    run(Config(n_plans=3, seed=8), out, log=lambda *_: None)
    if tamper == "image":
        p = next((out / "images").glob("*.png"))
        im = Image.open(p).convert("RGB")
        im.putpixel((5, 5), (0, 0, 0))
        im.save(p)
    else:
        lines = (out / "tasks.jsonl").read_text(encoding="utf-8").splitlines()
        t = json.loads(lines[0])
        t["answer"] = "tampered"
        lines[0] = json.dumps(t)
        (out / "tasks.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    assert main(["verify", "--out", str(out)]) == 1


def test_outputs_use_unix_line_endings_so_hashes_match_on_every_os(small_set, tmp_path):
    """Judges verify on Linux; a Windows CRLF tasks.jsonl would hash differently."""
    from planproof.metamorphic import MetaConfig, build_meta

    out, _ = small_set
    build_meta(MetaConfig(from_run=str(out), sample=5, transforms=["pad"]), tmp_path / "m", log=lambda *_: None)
    for f in (out / "tasks.jsonl", out / "plans.jsonl", out / "manifest.json",
              tmp_path / "m" / "tasks.jsonl", tmp_path / "m" / "manifest.json"):
        assert b"\r" not in f.read_bytes(), f
