import pytest

from pokemanager.models import IdentifyResult
from pokemanager.vision.bedrock import VisionError
from pokemanager.vision.identify import identify_card
from tests.fakes import CHARIZARD, FakeBedrock


def test_identify_parses_tool_use():
    fake = FakeBedrock({"record_card": CHARIZARD})
    r = identify_card(b"...", fake, "model")
    assert r == IdentifyResult("Charizard ex", "151", "199/165", "full art", 0.92)
    req = fake.last_request
    assert req["modelId"] == "model"
    assert req["toolConfig"]["toolChoice"] == {"tool": {"name": "record_card"}}
    content = req["messages"][0]["content"]
    assert content[0]["image"] == {"format": "jpeg", "source": {"bytes": b"..."}}


def test_identify_clamps_confidence():
    fake = FakeBedrock({"record_card": {**CHARIZARD, "confidence": 1.7}})
    assert identify_card(b"...", fake, "model").confidence == 1.0


def test_identify_missing_tool_use_raises():
    with pytest.raises(VisionError):
        identify_card(b"...", FakeBedrock({"record_card": None}), "model")


def test_identify_missing_field_raises():
    bad = {k: v for k, v in CHARIZARD.items() if k != "collector_number"}
    with pytest.raises(VisionError):
        identify_card(b"...", FakeBedrock({"record_card": bad}), "model")
