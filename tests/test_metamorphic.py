"""Label-free checking: edits that cannot change the answer, and the verdict logic."""
import json

import numpy as np
import pytest
from PIL import Image

from planproof.cli import main
from planproof.metamorphic import TRANSFORMS, MetaConfig, apply, build_meta, consistency, same_answer


@pytest.fixture(scope="module")
def img():
    im = Image.new("RGB", (120, 80), (255, 255, 255))
    for x in range(10, 60):
        im.putpixel((x, 20), (0, 0, 0))
    im.putpixel((100, 70), (200, 0, 0))
    return im


def test_four_quarter_turns_give_back_the_original(img):
    out = img
    for _ in range(4):
        out = apply("rot90", out)
    assert np.array_equal(np.asarray(out), np.asarray(img))


@pytest.mark.parametrize("name,size", [("rot90", (80, 120)), ("rot180", (120, 80)), ("rot270", (80, 120)),
                                       ("shrink", (90, 60))])
def test_edit_sizes(img, name, size):
    assert apply(name, img).size == size


def test_pad_keeps_the_drawing_untouched_inside_a_white_border(img):
    out = np.asarray(apply("pad", img))
    m = round(0.12 * 120)
    assert np.array_equal(out[m:m + 80, m:m + 120], np.asarray(img))
    assert (out[:m] == 255).all() and (out[:, :m] == 255).all()


def test_north_up_turns_by_the_arrow_angle(img):
    for rot in (90, 180, 270):
        assert np.array_equal(np.asarray(apply("north_up", img, rot)),
                              np.asarray(img.rotate(rot, expand=True, fillcolor=(255, 255, 255))))


@pytest.mark.parametrize("name", sorted(TRANSFORMS))
def test_edits_are_deterministic(img, name):
    assert np.array_equal(np.asarray(apply(name, img)), np.asarray(apply(name, img)))


@pytest.mark.parametrize("at,a,b,same", [
    ("int", 3, 3, True), ("int", 3, 4, False), ("number", 10.0, 10.4, True), ("number", 10.0, 11.0, False),
    ("direction", "NE", "NE", True), ("direction", "NE", "E", False), ("set", ["A", "B"], ["A", "B"], True),
])
def test_same_answer(at, a, b, same):
    assert same_answer({"answer_type": at}, a, b) is same


def _group(gid, at, gold, edits, family="f", compass=0):
    return {f"{gid}__{e}": {"id": f"{gid}__{e}", "meta_group": gid, "transform": e, "answer_type": at,
                            "answer": gold, "family": family, "knobs": {"compass_rot": compass}, "tolerance": 0.1}
            for e in edits}


def test_verdicts_without_an_answer_key():
    tasks = {**_group("a", "int", None, ["orig", "rot90", "pad"]), **_group("b", "int", None, ["orig", "rot90"]),
             **_group("c", "int", None, ["orig", "rot90"])}
    replies = {"a__orig": "4", "a__rot90": "4", "a__pad": "4",      # consistent
               "b__orig": "4", "b__rot90": "5",                     # provably wrong
               "c__orig": "4", "c__rot90": "I can't tell"}          # unparsed
    c = consistency(tasks, replies)
    assert (c["judged"], c["provably_wrong"], c["unparsed"]) == (2, 1, 1)
    assert c["flip_rate_by_transform"]["rot90"] == {"n": 2, "flipped": 1}
    assert "validation" not in c


def test_validation_counts_when_the_answer_is_known():
    tasks = {**_group("a", "direction", "N", ["orig", "rot90", "north_up"], "direction", 90),
             **_group("b", "direction", "S", ["orig", "rot90"], "direction", 0),
             **_group("c", "int", 3, ["orig", "rot90"])}
    replies = {"a__orig": "E", "a__rot90": "E", "a__north_up": "N",   # wrong as drawn, right north-up: caught
               "b__orig": "S", "b__rot90": "W",                       # right, then wrong when turned: caught
               "c__orig": "2", "c__rot90": "2"}                       # consistently wrong: missed
    c = consistency(tasks, replies)
    v = c["validation"]
    assert v["groups_with_a_real_error"] == 3
    assert v["caught_without_key"] == 2
    assert v["false_alarms"] == 0
    assert c["north_up_test"] == {"n": 1, "right_as_drawn": 0, "right_after_turning_north_up": 1}
    assert c["turn_away_test"] == {"n": 1, "right_north_up": 1, "right_after_turning_90": 0}


def test_a_flag_is_never_a_false_alarm_for_exact_answers():
    tasks = _group("a", "int", 3, ["orig", "rot90"])
    c = consistency(tasks, {"a__orig": "3", "a__rot90": "4"})
    assert c["validation"]["false_alarms"] == 0 and c["provably_wrong"] == 1


@pytest.fixture(scope="module")
def image_dir(tmp_path_factory, small_set_images):
    return small_set_images


@pytest.fixture(scope="module")
def small_set_images(tmp_path_factory, small_set):
    out, _ = small_set
    d = tmp_path_factory.mktemp("user_images")
    for p in sorted((out / "images").glob("*.png"))[:2]:
        (d / p.name).write_bytes(p.read_bytes())
    return d


def test_any_folder_of_images_becomes_a_task_set(tmp_path, small_set_images):
    m = build_meta(MetaConfig(images=str(small_set_images), transforms=["rot90", "pad"]), tmp_path / "m",
                   log=lambda *_: None)
    tasks = [json.loads(l) for l in (tmp_path / "m" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()]
    assert m["counts"]["base_questions"] == 2 * 3
    assert len(tasks) == 2 * 3 * 3
    assert all(t["answer"] is None for t in tasks)
    assert {t["transform"] for t in tasks} == {"orig", "rot90", "pad"}


def test_custom_questions_file(tmp_path, small_set_images):
    q = tmp_path / "q.jsonl"
    q.write_text(json.dumps({"key": "beds", "question": "How many bedrooms?", "answer_type": "int"}) + "\n",
                 encoding="utf-8")
    m = build_meta(MetaConfig(images=str(small_set_images), questions=str(q), transforms=["jpeg"]), tmp_path / "m",
                   log=lambda *_: None)
    assert m["counts"]["tasks"] == 2 * 2


def test_bad_questions_file_is_rejected(tmp_path, small_set_images):
    q = tmp_path / "q.jsonl"
    q.write_text(json.dumps({"question": "?", "answer_type": "essay"}) + "\n", encoding="utf-8")
    with pytest.raises(SystemExit):
        build_meta(MetaConfig(images=str(small_set_images), questions=str(q)), tmp_path / "m", log=lambda *_: None)


def test_from_run_keeps_answers_and_adds_north_up_only_for_turned_arrows(tmp_path, small_set):
    out, _ = small_set
    build_meta(MetaConfig(from_run=str(out), transforms=["rot90"]), tmp_path / "m", log=lambda *_: None)
    tasks = [json.loads(l) for l in (tmp_path / "m" / "tasks.jsonl").read_text(encoding="utf-8").splitlines()]
    assert all(t["answer"] is not None for t in tasks)
    for t in tasks:
        if t["transform"] == "north_up":
            assert t["knobs"]["compass_rot"] != 0


def test_label_free_set_is_repeatable(tmp_path, small_set_images):
    out = tmp_path / "m"
    assert main(["meta", "--images", str(small_set_images), "--transforms", "rot180", "--out", str(out)]) == 0
    assert main(["verify", "--out", str(out)]) == 0


def test_check_without_a_key_still_writes_the_task_set(tmp_path, small_set_images, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    out = tmp_path / "c"
    assert main(["check", str(small_set_images), "--out", str(out)]) == 0
    assert (out / "tasks.jsonl").exists()
