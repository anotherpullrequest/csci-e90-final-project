"""Test doubles shared across test modules."""
import io

from PIL import Image


class FakeBedrock:
    """Fake bedrock-runtime client. `replies` maps tool name -> tool input dict (or None for a text-only reply)."""

    def __init__(self, replies):
        self.replies = replies
        self.requests = []

    @property
    def last_request(self):
        return self.requests[-1]

    def converse(self, **req):
        self.requests.append(req)
        tool = req["toolConfig"]["toolChoice"]["tool"]["name"]
        reply = self.replies.get(tool)
        content = [{"text": "I cannot help with that."}] if reply is None else [
            {"toolUse": {"toolUseId": "t1", "name": tool, "input": reply}}]
        return {"output": {"message": {"role": "assistant", "content": content}},
                "usage": {"inputTokens": 1, "outputTokens": 1}}


def jpeg_bytes(width=600, height=825, exif_orientation=None, fmt="JPEG"):
    img = Image.new("RGB", (width, height), (200, 30, 30))
    buf = io.BytesIO()
    kwargs = {}
    if exif_orientation:
        exif = Image.Exif()
        exif[0x0112] = exif_orientation
        kwargs["exif"] = exif
    img.save(buf, fmt, **kwargs)
    return buf.getvalue()


CHARIZARD = {"name": "Charizard ex", "set_name": "151", "collector_number": "199/165", "variant": "full art",
             "confidence": 0.92}


def grade_reply(probs):
    return {
        "centering_lr": "55/45", "centering_tb": "60/40",
        "centering": {"score": 8.5, "note": "slightly left"},
        "corners": {"score": 9, "note": "sharp"},
        "edges": {"score": 9, "note": "clean"},
        "surface": {"score": 8, "note": "light print line"},
        "grade_probabilities": probs,
        "confidence": 0.7,
    }


class FakeKB:
    def __init__(self, texts):
        self.texts = texts
        self.calls = []

    def retrieve(self, **req):
        self.calls.append(req)
        return {"retrievalResults": [{"content": {"text": t}} for t in self.texts]}


def estimate(probs):
    from pokemanager.models import GradeEstimate, SubScore
    from pokemanager.vision.grade import grade_range
    s = SubScore(9.0, "ok")
    low, high = grade_range(probs)
    return GradeEstimate("55/45", "60/40", s, s, s, s, dict(probs), low, high, 0.7)


def test_settings(**overrides):
    from pokemanager.config import Settings
    base = dict(region="us-east-1", bedrock_model_id="model", kb_id=None, photos_bucket="photos",
                table_catalog="catalog", table_prices="prices", table_uploads="uploads", table_inventory="inventory",
                table_grading="grading", table_sessions="sessions", table_price_history="price_history", table_listings="listings", table_wallets="wallets", table_market_orders="market_orders", table_grading_orders="grading_orders", table_shop_orders="shop_orders", table_returns="returns", table_pending_confirmations="pending_confirmations", table_decisions="decisions", table_frontpage="frontpage", cognito_domain="auth.example.com",
                cognito_client_id="client", cognito_user_pool_id="us-east-1_abc", base_url="https://testserver",
                session_secret="s" * 48)
    return Settings(**{**base, **overrides})


test_settings.__test__ = False
