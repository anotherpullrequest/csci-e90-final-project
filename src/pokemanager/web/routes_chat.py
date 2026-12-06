"""Chat panel: POST a message, then stream the assistant's reply (SSE) from AgentCore Runtime."""
import html
import json
import uuid

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, StreamingResponse

from pokemanager.agent.prompt import display_name
from pokemanager.gateway.rules import kebab
from pokemanager.models import User
from pokemanager.web.app import money
from pokemanager.web.auth import COOKIE, current_user
from pokemanager.web.runtime_client import get_runtime
from pokemanager.web.tokens import access_token

router = APIRouter()
UNAVAILABLE = "The assistant is unavailable right now"
TOOL_LABELS = {"get_inventory": "Checked your collection", "get_prices": "Looked up prices",
               "search_marketplace": "Searched the marketplace", "get_grading": "Read a grading check",
               "search_grading_guide": "Read the grading guide", "get_orders": "Read your Shop orders",
               "buy_listing": "Buy", "list_for_sale": "List for sale", "submit_grading": "Submit for grading",
               "return_order": "Return"}
CONFIRM_LABEL = {"buy_listing": "purchase", "list_for_sale": "listing"}
# Where a read tool's status line links to (the page the assistant just looked at).
TOOL_PAGES = {"get_inventory": "/", "search_marketplace": "/marketplace", "get_orders": "/orders"}


class DictStore:
    """Per-user chat state (chat session id, note for the next turn)."""

    def __init__(self, d: dict):
        self.d = d

    def get(self, key, default=None):
        return self.d.get(key, default)

    def set(self, key, value):
        self.d[key] = value

    def pop(self, key):
        return self.d.pop(key, None)


class SessionStore(DictStore):
    """Chat state kept in the user's server-side session row."""

    def __init__(self, repo, sid: str):
        self.repo, self.sid = repo, sid
        super().__init__(repo.get(sid) or {})

    def set(self, key, value):
        super().set(key, value)
        self.repo.update(self.sid, self.d)

    def pop(self, key):
        v = super().pop(key)
        self.repo.update(self.sid, self.d)
        return v


def chat_store(request: Request) -> DictStore:
    return SessionStore(request.app.state.deps.repos.sessions, request.cookies.get(COOKIE, ""))


def chat_session_id(store: DictStore) -> str:
    sid = store.get("chat_session_id")
    if not sid:
        sid = "pm-" + uuid.uuid4().hex  # Runtime wants ≥ 33 characters
        store.set("chat_session_id", sid)
    return sid


def _turns(request: Request) -> dict:
    if not hasattr(request.app.state, "chat_turns"):
        request.app.state.chat_turns = {}
    return request.app.state.chat_turns


@router.post("/chat", response_class=HTMLResponse)
def post_chat(request: Request, message: str = Form(..., max_length=2000), user: User = Depends(current_user),
              store: DictStore = Depends(chat_store)):
    text = message.strip()
    if not text:
        return HTMLResponse("")
    turn = uuid.uuid4().hex
    _turns(request)[turn] = (user.sub, text)
    chat_session_id(store)
    return HTMLResponse(
        f'<div class="msg me">{html.escape(text)}</div>'
        f'<div class="msg bot" data-stream="/chat/stream/{turn}"><span class="spinner"></span></div>')


@router.post("/chat/new", response_class=HTMLResponse)
def new_chat(user: User = Depends(current_user), store: DictStore = Depends(chat_store)):
    store.pop("chat_session_id")
    store.pop("chat_note")
    return HTMLResponse('<p class="muted">New chat started.</p>')


def tool_html(e: dict) -> str:
    tool = e.get("tool", "")
    label = html.escape(TOOL_LABELS.get(tool, tool))
    status, rule = e.get("status"), e.get("rule")
    if e.get("confirm") and status == "deny":
        cid, cents = e["confirm"]
        what = CONFIRM_LABEL.get(tool, "action")
        return (f'<div class="tool needs">Needs your confirmation ({html.escape(kebab(rule))})'
                f'<form hx-post="/confirmations/{html.escape(str(cid))}" hx-swap="outerHTML">'
                f'<button class="btn" type="submit">Confirm {money(int(cents))} {what}</button></form></div>')
    if status == "deny":
        return f'<div class="tool deny">{label} — Denied: {html.escape(kebab(rule))}</div>'
    if status == "error":
        return f'<div class="tool err">{label} — didn\'t work</div>'
    if tool in TOOL_PAGES:
        return f'<div class="tool ok"><a href="{TOOL_PAGES[tool]}" target="_blank" rel="noopener">{label}</a></div>'
    return f'<div class="tool ok">{label}</div>'


def _sse(event: str, data: str) -> str:
    return f"event: {event}\n" + "".join(f"data: {line}\n" for line in data.split("\n")) + "\n"


@router.get("/chat/stream/{turn}")
async def stream(turn: str, request: Request, user: User = Depends(current_user),
                 store: DictStore = Depends(chat_store), token: str = Depends(access_token),
                 runtime=Depends(get_runtime)):
    entry = _turns(request).pop(turn, None)
    if entry is None or entry[0] != user.sub:
        raise HTTPException(404, "unknown turn")
    message = entry[1]
    note = store.pop("chat_note")
    if note:
        message = f"[{note}]\n{message}"
    session_id = chat_session_id(store)

    async def gen():
        try:
            async for e in runtime.stream(token, session_id, message, name=display_name(user.email)):
                kind = e.get("type")
                if kind == "text":
                    yield _sse("text", json.dumps(e.get("text", "")))
                elif kind == "tool":
                    # As data first (the Live tab lights the Gateway lane from it), then as the chat fragment.
                    yield _sse("tool", json.dumps({k: e.get(k) for k in ("tool", "status", "rule", "confirm")}))
                    yield _sse("html", tool_html(e))
                elif kind == "done":
                    break
        except Exception:  # noqa: BLE001 - the page must keep working
            yield _sse("html", f'<div class="tool err">{UNAVAILABLE}</div>')
        yield _sse("done", "{}")

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
