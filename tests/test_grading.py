"""The grader is rules only (no AI judge). It must read honest answers and refuse to reward hedging."""
import pytest

from planproof.grading import parse, parse_reply, score

ROOMS = ["Kitchen", "Living Room", "Bedroom 1", "Bedroom 2", "Bathroom", "Dining", "Store"]


@pytest.mark.parametrize("answer_type,text,expected", [
    ("int", "3", 3),
    ("int", "There are 7 rooms.", 7),
    ("int", "three", 3),
    ("int", "Bedroom 2 has 3 doors", 3),
    ("int", "**4**", 4),
    ("number", "12.5", 12.5),
    ("number", "12,5", 12.5),
    ("number", "About 14.75 m²", 14.75),
    ("yesno", "Yes", "yes"),
    ("yesno", "No, the total is off.", "no"),
    ("direction", "NE", "NE"),
    ("direction", "north-east", "NE"),
    ("direction", "Northwest", "NW"),
    ("direction", "south east", "SE"),
    ("direction", "S", "S"),
    ("direction", "The Kitchen's to the W", "W"),
    ("direction", "NE (north-east)", "NE"),
    ("choice", "Kitchen", "Kitchen"),
    ("choice", "the living room", "Living Room"),
    ("choice", "BR2", "Bedroom 2"),
    ("choice", "KIT", "Kitchen"),
])
def test_reads_honest_answers(answer_type, text, expected):
    assert parse(answer_type, text, ROOMS) == expected


@pytest.mark.parametrize("answer_type,text", [
    ("int", "2 or 3"),
    ("int", "2-3"),
    ("int", "3/4"),
    ("int", "between 4 to 6"),
    ("number", "10 to 12"),
    ("number", "around 9 or 10"),
    ("yesno", "yes/no"),
    ("yesno", "Yes and no"),
    ("direction", "N or NE"),
    ("direction", "either east or west"),
    ("direction", "NE/E"),
    ("choice", "Kitchen or Dining"),
    ("choice", "Bedroom 1, Bedroom 2"),
    ("int", ""),
    ("direction", "I cannot tell"),
])
def test_hedged_or_empty_replies_get_no_answer(answer_type, text):
    assert parse(answer_type, text, ROOMS) is None


@pytest.mark.parametrize("reply,expected", [
    ("Let me count the doors. The kitchen has 2, the hall has 3...\nAnswer: 5", 5),
    ("Counting rooms: Bedroom 1, Bedroom 2, Kitchen, Bath.\n\nFinal answer: 4", 4),
    ("I see 3 bedrooms, 1 kitchen and 2 bathrooms, so in total\n6", 6),
])
def test_long_reasoning_uses_the_final_line(reply, expected):
    assert parse_reply("int", reply) == expected


def _t(at, gold, **kw):
    return {"answer_type": at, "answer": gold, "tolerance": 0.10, "choices": ROOMS, **kw}


@pytest.mark.parametrize("reply,s,correct", [
    ("10.0", 1.0, True), ("10.4", 1.0, True), ("9.6", 1.0, True),
    ("10.9", 0.5, False), ("9.1", 0.5, False), ("11.5", 0.0, False), ("", 0.0, False),
])
def test_numbers_get_weighted_partial_credit(reply, s, correct):
    r = score(_t("number", 10.0), reply)
    assert r["score"] == s and r["correct"] == correct


def test_sets_need_the_exact_list_but_get_f1_credit():
    t = _t("set", ["Bathroom", "Kitchen"])
    assert score(t, "Kitchen, Bathroom")["correct"] is True
    half = score(t, "Kitchen")
    assert half["correct"] is False and half["score"] == pytest.approx(2 / 3, abs=1e-3)


def test_listing_every_room_does_not_game_a_set_question():
    t = _t("set", ["Kitchen"])
    r = score(t, ", ".join(ROOMS))
    assert r["correct"] is False and r["score"] < 0.3


def test_naming_every_room_does_not_game_a_choice_question():
    assert score(_t("choice", "Kitchen"), " ".join(ROOMS))["score"] == 0.0


def test_unlabelled_tasks_are_parsed_but_not_scored():
    r = score({"answer_type": "int", "answer": None}, "4")
    assert r == {"parsed": 4, "correct": None, "score": None}


def test_grading_is_deterministic():
    t = _t("direction", "NE")
    assert all(score(t, "North-east")["correct"] for _ in range(50))
