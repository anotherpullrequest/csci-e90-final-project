from pokemanager.grading.guide import retrieve_guide
from tests.fakes import FakeKB


def test_retrieve_guide_falls_back_to_file():
    text = retrieve_guide("centering", kb_client=None, kb_id=None)
    assert "PSA 10" in text and len(text) <= 6000


def test_retrieve_guide_uses_kb_when_configured():
    kb = FakeKB(["passage one", "passage two"])
    assert retrieve_guide("q", kb, "KB123") == "passage one\n\npassage two"
    call = kb.calls[0]
    assert call["knowledgeBaseId"] == "KB123" and call["retrievalQuery"] == {"text": "q"}
    assert call["retrievalConfiguration"]["vectorSearchConfiguration"]["numberOfResults"] == 5


def test_retrieve_guide_truncates():
    assert len(retrieve_guide("q", FakeKB(["x" * 9000]), "KB", max_chars=100)) == 100


def test_retrieve_guide_falls_back_when_kb_returns_nothing():
    text = retrieve_guide("centering", FakeKB([]), "KB123")
    assert "PSA 10" in text


class BrokenKB:
    def retrieve(self, **req):
        raise RuntimeError("AccessDeniedException")


def test_retrieve_guide_falls_back_when_kb_fails():
    text = retrieve_guide("centering", BrokenKB(), "KB123")
    assert "PSA 10" in text
