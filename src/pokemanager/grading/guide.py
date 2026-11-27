"""Grading standards text: Bedrock Knowledge Base when configured, bundled file otherwise."""
from importlib.resources import files


def _fallback() -> str:
    return files("pokemanager.grading").joinpath("grading_guide.md").read_text(encoding="utf-8")


def retrieve_guide(query: str, kb_client, kb_id: str | None, max_chars: int = 6000) -> str:
    if kb_id and kb_client is not None:
        resp = kb_client.retrieve(
            knowledgeBaseId=kb_id, retrievalQuery={"text": query},
            retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": 5}})
        text = "\n\n".join(r["content"]["text"] for r in resp.get("retrievalResults", [])[:5])
    else:
        text = _fallback()
    return text[:max_chars]
