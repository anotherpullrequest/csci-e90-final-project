"""Grading standards text: Bedrock Knowledge Base when configured, bundled file otherwise.

The bundled file is also the fallback when the Knowledge Base returns no passages (for example before its first
ingestion has finished) or the retrieve call fails: a grading run must never see an empty guide.
"""
import json
from importlib.resources import files


def _fallback() -> str:
    return files("pokemanager.grading").joinpath("grading_guide.md").read_text(encoding="utf-8")


def retrieve_guide(query: str, kb_client, kb_id: str | None, max_chars: int = 6000) -> str:
    text = ""
    if kb_id and kb_client is not None:
        try:
            resp = kb_client.retrieve(
                knowledgeBaseId=kb_id, retrievalQuery={"text": query},
                retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": 5}})
            text = "\n\n".join(r["content"]["text"] for r in resp.get("retrievalResults", [])[:5])
        except Exception as exc:  # noqa: BLE001 - any retrieval failure falls back to the bundled guide
            print(json.dumps({"guide_fallback": type(exc).__name__, "kb_id": kb_id}))
    return (text or _fallback())[:max_chars]
