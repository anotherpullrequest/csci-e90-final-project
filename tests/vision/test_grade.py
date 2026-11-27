import pytest

from pokemanager.models import SubScore
from pokemanager.vision.bedrock import VisionError
from pokemanager.vision.grade import grade_card, grade_range
from tests.fakes import FakeBedrock, grade_reply


def test_grade_range_covers_80_percent():
    assert grade_range({10: 0.1, 9: 0.5, 8: 0.3, 7: 0.1}) == (8, 9)


def test_grade_range_ties_prefer_higher_grade():
    assert grade_range({10: 0.45, 9: 0.45, 8: 0.1}, coverage=0.4) == (10, 10)


def test_grade_normalizes_probabilities():
    fake = FakeBedrock({"record_grade": grade_reply({"9": 2, "8": 2, "11": 5, "7": -1})})
    e = grade_card(b"f", b"b", "guide", fake, "m")
    assert e.grade_probabilities == {9: 0.5, 8: 0.5}
    assert (e.grade_low, e.grade_high) == (8, 9)
    assert e.corners == SubScore(9.0, "sharp") and e.centering_lr == "55/45" and e.confidence == 0.7
    content = fake.last_request["messages"][0]["content"]
    assert [c["image"]["source"]["bytes"] for c in content if "image" in c] == [b"f", b"b"]
    assert "guide" in content[-1]["text"]


def test_grade_all_zero_probabilities_raises():
    with pytest.raises(VisionError):
        grade_card(b"f", b"b", "guide", FakeBedrock({"record_grade": grade_reply({"9": 0, "12": 3})}), "m")


def test_grade_missing_tool_use_raises():
    with pytest.raises(VisionError):
        grade_card(b"f", b"b", "guide", FakeBedrock({"record_grade": None}), "m")


def test_grade_accepts_json_string_probabilities():
    fake = FakeBedrock({"record_grade": grade_reply('{"9": 1, "8": 1}')})
    assert grade_card(b"f", b"b", "guide", fake, "m").grade_probabilities == {9: 0.5, 8: 0.5}


def test_grade_non_object_probabilities_raises_vision_error():
    with pytest.raises(VisionError):
        grade_card(b"f", b"b", "guide", FakeBedrock({"record_grade": grade_reply([0.5, 0.5])}), "m")
