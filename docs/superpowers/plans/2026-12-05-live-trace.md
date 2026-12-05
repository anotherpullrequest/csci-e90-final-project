# Live Trace Tab Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A `/live` tab where the Add card form or the Assistant sits on the left and the matching architecture lane lights up on the right from real signals, with a per-user, replayable transaction history underneath.

**Architecture:** No new AWS resources. Two new DynamoDB reads (uploads by user, decisions by user) feed a pure-Python history builder. The page reuses the existing upload script and chat stream through shared Jinja fragments; those scripts emit DOM events (`pm:upload`, `pm:chat`, `pm:tool`) that a page-local controller maps onto SVG box classes. Estimated hops run on timers after the previous real signal and keep an `est.` tag.

**Tech Stack:** FastAPI + Jinja2, htmx 1.9 (polling, chat), inline SVG, vanilla JS, pytest with the moto DynamoDB fixtures in `tests/conftest.py`.

**Spec:** `docs/superpowers/specs/2026-12-05-live-trace-design.md`

## Global Constraints

- Python 3.12, `ruff check src tests infra` clean, `.venv/bin/python -m pytest -q` green before each commit.
- No new tables, Lambdas or CDK changes.
- Node ids (photo lane): `browser cloudfront alb web s3 eventbridge stepfn identify grade ddb claude kb`; (gateway lane): `g-browser g-web runtime g-claude req cedar tool g-ddb resp decisions`.
- Box classes: `on`, `est`, `done`, `allow`, `deny`. Estimated stagger 300 ms. Transition 250 ms.
- History: newest first, at most 30 rows, only the signed-in user's. `admin_override` rows show as kind "Admin review", not replayable.
- `/add` and the floating chat panel keep their current behaviour when `next` is absent.
- Commit only the files each task names; the working tree already holds unrelated uncommitted work.

## Review Focus

1. A user with no uploads and no decisions opens `/live`: history says "Nothing yet", page renders, no 500. (Task 5)
2. A decision row with no `trusted_facts` amount or id (e.g. `get_inventory`) gets a title and sentence without `None`/`—` artefacts. (Task 2)
3. An upload whose `best_card_id` no longer exists in the catalog still gets a row ("unmatched photo"). (Task 2)
4. The status poll on `/live` with `next=live` must keep `next` on every self-poll and Confirm form, or the user silently lands on `/cards/...` mid-demo. (Task 3)
5. A tool event with `status: "error"` lights Cedar as deny-coloured but the sentence says "didn't work", not "Denied". (Task 2 for history, Task 6 for live mapping)

---

### Task 1: Repo reads — uploads by user, decisions by user

**Files:**
- Modify: `src/pokemanager/repos/tables.py` (class `UploadsRepo`, after `get`)
- Modify: `src/pokemanager/repos/market.py` (class `DecisionsRepo`, after `_user_rows`)
- Test: `tests/repos/test_live_reads.py`

**Interfaces:**
- Produces: `UploadsRepo.list(self, user_sub: str) -> list[Upload]` sorted by `created_at` desc (None last).
- Produces: `DecisionsRepo.recent(self, user_sub: str, limit: int = 30) -> list[dict]` sorted by `(ts, sk)` desc, truncated to `limit`.

- [ ] **Step 1: Write the failing tests**

```python
from pokemanager.models import Upload


def test_uploads_list_is_per_user_newest_first(repos):
    repos.uploads.create("ash", "u1"); repos.uploads.create("ash", "u2"); repos.uploads.create("misty", "m1")
    repos.uploads.table.update_item(Key={"user_sub": "ash", "upload_id": "u1"},
                                    UpdateExpression="SET created_at = :t", ExpressionAttributeValues={":t": 100})
    rows = repos.uploads.list("ash")
    assert [u.upload_id for u in rows] == ["u2", "u1"] and all(isinstance(u, Upload) for u in rows)


def test_uploads_list_empty(repos):
    assert repos.uploads.list("nobody") == []


def test_decisions_recent_newest_first_and_limited(repos):
    for ts in (10, 30, 20):
        repos.decisions.record({"user_sub": "ash", "ts": ts, "tool": "get_prices", "decision": "allow"})
    repos.decisions.record({"user_sub": "misty", "ts": 40, "tool": "get_prices", "decision": "allow"})
    repos.decisions.stash("k", {"x": 1}, now=50)
    assert [r["ts"] for r in repos.decisions.recent("ash")] == [30, 20, 10]
    assert [r["ts"] for r in repos.decisions.recent("ash", limit=2)] == [30, 20]
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/repos/test_live_reads.py -q`
Expected: FAIL with `AttributeError: 'UploadsRepo' object has no attribute 'list'`

- [ ] **Step 3: Implement both methods**

`UploadsRepo.list`: `_query_all(self.table, KeyConditionExpression=Key("user_sub").eq(user_sub))`, build `Upload` the way `get` does (factor the item→Upload code into `_to_upload(d)`), sort by `created_at or 0` desc.
`DecisionsRepo.recent`: `sorted(self._user_rows(user_sub), key=lambda r: (int(r["ts"]), r["sk"]), reverse=True)[:limit]`.

- [ ] **Step 4: Run tests, lint**

Run: `.venv/bin/python -m pytest tests/repos/test_live_reads.py tests/repos -q && .venv/bin/ruff check src tests`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add tests/repos/test_live_reads.py src/pokemanager/repos/tables.py src/pokemanager/repos/market.py
git commit -m "feat(repos): list uploads and recent decisions per user for the Live tab"
```

---

### Task 2: History builder — rows, sentences, replay steps

**Files:**
- Create: `src/pokemanager/web/live_history.py`
- Test: `tests/web/test_live_history.py`

**Interfaces:**
- Consumes: Task 1 methods; `repos.catalog.get(card_id) -> CatalogCard | None`; `repos.grading.get(user_sub, upload_id) -> (GradeEstimate, GradingResult | None) | None`; `pokemanager.gateway.rules.RULE_TEXT`, `kebab`; `pokemanager.web.routes_chat.TOOL_LABELS`; `pokemanager.web.app.money`.
- Produces:
  - `history_rows(repos, user_sub: str, limit: int = 30) -> list[dict]`, each row:
    `{"id": str, "lane": "photo"|"gateway", "kind": str, "title": str, "outcome": str, "pill": "ok"|"allow"|"deny"|"run"|"muted", "did": str, "at": int, "steps": list | None}`.
  - `describe_upload(u: Upload, card: CatalogCard | None, graded) -> str`, `describe_decision(row: dict) -> str`.
  - `replay_steps(lane: str, outcome: str) -> list[list]`: items `[ms, {node: cls, ...}, text]` (text may be `""`), following the spec's two lighting tables with 300 ms stagger; `outcome` is one of `ready failed confirmed` for photo, `allow deny error` for gateway; `None` for admin rows.
  - `PHOTO_STEPS: dict[str, list]`, `GATEWAY_STEPS: dict[str, list]` module constants that `replay_steps` returns copies of; Task 6's live controller reuses the same per-status fragments through `data-steps`.

- [ ] **Step 1: Write the failing tests**

```python
from pokemanager.models import CatalogCard, CardPrices, GradeEstimate, GradingResult, SubScore
from pokemanager.web.live_history import describe_decision, describe_upload, history_rows, replay_steps


def test_history_merges_uploads_and_decisions_newest_first(repos):
    repos.catalog.put_many([CatalogCard("c1", "Charizard", "base1", "Base Set", "4", 102, None)])
    repos.uploads.create("ash", "u1")
    repos.uploads.table.update_item(Key={"user_sub": "ash", "upload_id": "u1"},
                                    UpdateExpression="SET created_at = :t, #s = :s, best_card_id = :c",
                                    ExpressionAttributeNames={"#s": "status"}, ExpressionAttributeValues={":t": 200, ":s": "ready", ":c": "c1"})
    repos.decisions.record({"user_sub": "ash", "ts": 300, "tool": "buy_listing", "decision": "deny", "rule_id": "confirm_large_purchase",
                            "trusted_facts": {"listing_id": "L-42", "price_cents": 15000}, "source": "agent"})
    repos.decisions.record({"user_sub": "ash", "ts": 100, "tool": "get_inventory", "decision": "allow", "trusted_facts": {}})
    repos.decisions.record({"user_sub": "misty", "ts": 400, "tool": "get_inventory", "decision": "allow"})
    rows = history_rows(repos, "ash")
    assert [r["at"] for r in rows] == [300, 200, 100]
    assert rows[0]["lane"] == "gateway" and rows[0]["outcome"] == "DENY" and rows[0]["pill"] == "deny"
    assert rows[0]["title"] == "L-42 · $150.00" and "confirm-large-purchase" in rows[0]["did"]
    assert rows[1]["lane"] == "photo" and rows[1]["kind"] == "Upload" and rows[1]["title"] == "Charizard · Base Set 4/102"
    assert rows[2]["title"] == "Checked your collection" and "None" not in rows[2]["did"]
    assert all(r["steps"] for r in rows)


def test_upload_rows_in_flight_and_unmatched(repos):
    repos.uploads.create("ash", "u1")  # status uploaded
    repos.uploads.create("ash", "u2")
    repos.uploads.set_status("ash", "u2", "failed", error="no match")
    repos.uploads.table.update_item(Key={"user_sub": "ash", "upload_id": "u2"}, UpdateExpression="SET best_card_id = :c",
                                    ExpressionAttributeValues={":c": "gone"})
    rows = {r["id"]: r for r in history_rows(repos, "ash")}
    assert rows["u1"]["pill"] == "run" and rows["u1"]["outcome"] == "uploaded" and rows["u1"]["steps"] is None
    assert rows["u2"]["title"] == "unmatched photo" and rows["u2"]["did"] == "Could not match the photos · no match"


def test_describe_upload_ready_uses_grading_row():
    est = GradeEstimate("50/50", "55/45", SubScore(8, ""), SubScore(8, ""), SubScore(8, ""), SubScore(8, ""), {8: 0.6}, 7, 9, 0.8)
    res = GradingResult(30000, 10000, 2500, 500, 17000, True)
    card = CatalogCard("c1", "Charizard", "base1", "Base Set", "4", 102, None)
    u = type("U", (), {"status": "ready", "error": None})()
    assert describe_upload(u, card, (est, res)) == "Identified as Charizard · Base Set #4 · est. PSA 7–9 · worth grading: yes"
    u.status = "confirmed"
    assert describe_upload(u, card, None) == "Added to the collection as Charizard"


def test_describe_decision_variants():
    assert describe_decision({"tool": "buy_listing", "decision": "allow", "source": "confirm", "trusted_facts": {"price_cents": 15000}}) == "You confirmed · Buy $150.00 · allowed"
    assert describe_decision({"tool": "return_order", "decision": "deny", "rule_id": "return_window_closed", "trusted_facts": {}}).startswith("Denied by return-window-closed · ")
    assert describe_decision({"tool": "get_prices", "decision": "error", "trusted_facts": {}}) == "Looked up prices · didn't work"
    assert describe_decision({"tool": "admin_override", "decision": "approved", "source": "admin", "refund_cents": 4200}) == "An admin approved your return exception · refund $42.00"


def test_admin_override_rows_are_not_replayable(repos):
    repos.decisions.record({"user_sub": "ash", "ts": 5, "tool": "admin_override", "decision": "declined", "source": "admin"})
    [r] = history_rows(repos, "ash")
    assert r["kind"] == "Admin review" and r["outcome"] == "DECLINED" and r["steps"] is None and r["pill"] == "muted"


def test_replay_steps_shapes():
    deny = replay_steps("gateway", "deny")
    assert deny[0][0] == 0 and "g-browser" in deny[0][1]
    assert any(st[1].get("cedar") == "deny" for st in deny) and not any("tool" in st[1] and st[1]["tool"] == "on" for st in deny)
    allow = replay_steps("gateway", "allow")
    assert any(st[1].get("tool") == "on" for st in allow) and any(st[1].get("decisions") == "allow" for st in allow)
    photo = replay_steps("photo", "failed")
    assert any(st[1].get("ddb") == "deny" for st in photo) and any(st[1].get("eventbridge") == "est" for st in photo)
    assert all(a[0] <= b[0] for a, b in zip(photo, photo[1:]))
```

(`SubScore` fields: check `src/pokemanager/models.py` and adjust the constructor call to its real signature.)

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/web/test_live_history.py -q`
Expected: FAIL with `ModuleNotFoundError: pokemanager.web.live_history`

- [ ] **Step 3: Implement `live_history.py`**

Rules the tests pin:
- Upload title: `f"{card.name} · {card.set_name} {card.local_id}/{card.set_card_count}"` when the best card exists, else `"unmatched photo"`. Outcome = status; pill `run` for `uploaded identifying grading`, `ok` for `ready confirmed`, `deny` for `failed`; `steps = None` while in flight, else `replay_steps("photo", status)`; `id = upload_id`; `at = created_at or 0`.
- `describe_upload`: ready → `"Identified as {name} · {set} #{local_id} · est. PSA {low}–{high} · worth grading: yes|no"` (omit the two trailing parts when `graded` is None or the result is None; "unmatched photo" when no card: `"Could not match the photos"`), failed → `"Could not match the photos · {error}"`, confirmed → `"Added to the collection as {name}"`, in flight → `"Processing…"`.
- Decision kind = `TOOL_LABELS.get(tool, tool)`; title = `" · ".join` of the present parts among `listing_id`, `item_id`, `order_id`, then `money(amount)` for the first of `price_cents ask_cents item_price_cents refund_cents` present; empty title falls back to the kind. Outcome `ALLOW/DENY/ERROR` (pill same lowercased); `id = sk`; `at = ts`; `steps = replay_steps("gateway", decision)`.
- `describe_decision`: `source == "confirm"` → `"You confirmed · {label} {money} · allowed"`; allow → `"{label}{' ' + money if amount} · allowed"`; deny → `"Denied by {kebab(rule_id)} · {RULE_TEXT.get(rule_id, '')}"` (rule text keyed by the rule's name; drop the trailing clause when unknown); error → `"{label} · didn't work"`; `admin_override` → `"An admin {decision} your return exception"` + `" · refund {money(refund_cents)}"` when present.
- Admin rows: kind `"Admin review"`, outcome `decision.upper()`, pill `muted`, steps `None`.
- `PHOTO_STEPS` and `GATEWAY_STEPS`: encode the spec's two tables literally; both start with the browser box at 0 ms, stagger 300 ms, `est` entries carry text ending in `"(est.)"`.

- [ ] **Step 4: Run tests, lint**

Run: `.venv/bin/python -m pytest tests/web/test_live_history.py -q && .venv/bin/ruff check src tests`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pokemanager/web/live_history.py tests/web/test_live_history.py
git commit -m "feat(live): per-user transaction history with sentences and replay steps"
```

---

### Task 3: Shared upload fragment, status attributes, stay-on-page confirm

**Files:**
- Create: `src/pokemanager/web/templates/_upload_form.html` (form + `#status` + the script from `add.html`)
- Modify: `src/pokemanager/web/templates/add.html` (include the fragment; add the Live link)
- Modify: `src/pokemanager/web/templates/upload_status.html`
- Modify: `src/pokemanager/web/routes_upload.py:62-100` (`upload_status`, `confirm`)
- Test: `tests/web/test_upload.py`

**Interfaces:**
- Produces: the fragment's form has `id="upload-form"` and reads `data-next` (empty or `"live"`); the script dispatches `document` CustomEvents `pm:upload` with `detail = {step, upload_id?, name?}`, steps `presign presigned s3 uploaded error`.
- Produces: `GET /uploads/{id}/status?next=live` → root panel carries `data-upload-status="<status>"` always; with `next=live` its self-poll URL, the Try-again link (`/live`) and every Confirm form (`hx-post`, `hx-target="#status"`, hidden `next`) carry `next=live`.
- Produces: `POST /uploads/{id}/confirm` with form field `next=live` → 200, body = the status fragment rendered for status `confirmed` ("Added. <a href=/cards/{id}>Open the card</a>."). Without `next` → unchanged 303.

- [ ] **Step 1: Write the failing tests** (append to `tests/web/test_upload.py`)

```python
def test_status_carries_data_attribute_and_next(client, deps, ready_upload):
    t = client.get(f"/uploads/{ready_upload}/status?next=live").text
    assert 'data-upload-status="ready"' in t
    assert f'hx-post="/uploads/{ready_upload}/confirm"' in t and 'hx-target="#status"' in t
    assert '<input type="hidden" name="next" value="live">' in t
    plain = client.get(f"/uploads/{ready_upload}/status").text
    assert 'data-upload-status="ready"' in plain and "hx-post" not in plain and 'name="next"' not in plain


def test_status_processing_keeps_next_on_poll_and_failed_links_back_to_live(client, deps):
    deps.repos.uploads.create("ash", "p2")
    assert 'hx-get="/uploads/p2/status?next=live"' in client.get("/uploads/p2/status?next=live").text
    deps.repos.uploads.set_status("ash", "p2", "failed", error="x")
    assert 'href="/live"' in client.get("/uploads/p2/status?next=live").text


def test_confirm_with_next_live_stays_in_place(client, deps, ready_upload):
    r = client.post(f"/uploads/{ready_upload}/confirm", data={"card_id": "sv03.5-199", "next": "live"}, follow_redirects=False)
    assert r.status_code == 200 and 'data-upload-status="confirmed"' in r.text and f"/cards/{ready_upload}" in r.text
    assert deps.repos.uploads.get("ash", ready_upload).status == "confirmed"


def test_add_page_includes_shared_form_and_live_link(client):
    t = client.get("/add").text
    assert 'id="upload-form"' in t and 'href="/live"' in t and "pm:upload" in t
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/web/test_upload.py -q`
Expected: the four new tests FAIL (missing attributes / 303 instead of 200)

- [ ] **Step 3: Implement**

- `_upload_form.html`: move the form, `#status` div and script out of `add.html`; the form gets `data-next="{{ next|default('') }}"`; the script reads `form.dataset.next`, dispatches `pm:upload` events at the five points, and sets `hx-get` to `/uploads/<id>/status` + (`?next=live` when set).
- `add.html`: `{% include "_upload_form.html" %}` and under it `<p class="muted"><a href="/live">Watch it travel on the Live tab →</a></p>`.
- `upload_status.html`: every branch's root `<div class="panel" ... data-upload-status="{{ upload.status }}">`; `{% set q = "?next=live" if next == "live" else "" %}` used in the poll URL and the hx-vals; Try-again `href="{{ '/live' if next == 'live' else '/add' }}"`; each Confirm form: `{% if next == "live" %}hx-post="/uploads/{{ id }}/confirm" hx-target="#status" hx-swap="innerHTML"{% else %}method="post" action="..."{% endif %}` plus the hidden `next` input when live.
- `routes_upload.upload_status(upload_id, request, next: str = "", user=...)`: pass `next` into the template context (factor the context build into `_status_ctx(deps, user, upload) -> dict` so `confirm` can reuse it).
- `routes_upload.confirm(..., next: str = Form(""))`: after `set_status(... "confirmed")`, `if next == "live": return _render(request, "upload_status.html", {**_status_ctx(...), "next": "live"})`.

- [ ] **Step 4: Run tests, lint**

Run: `.venv/bin/python -m pytest tests/web/test_upload.py -q && .venv/bin/ruff check src tests`
Expected: PASS (all existing upload tests still green)

- [ ] **Step 5: Commit**

```bash
git add src/pokemanager/web/templates/_upload_form.html src/pokemanager/web/templates/add.html src/pokemanager/web/templates/upload_status.html src/pokemanager/web/routes_upload.py tests/web/test_upload.py
git commit -m "feat(upload): shared upload fragment, status data attribute, stay-on-page confirm for Live"
```

---

### Task 4: Chat tool events as data, inline chat fragment

**Files:**
- Modify: `src/pokemanager/web/routes_chat.py:130-147` (`stream`)
- Create: `src/pokemanager/web/templates/_chat_inline.html`
- Modify: `src/pokemanager/web/templates/_chat.html` (move the `stream(el)` function into a shared `_chat_stream_js.html` fragment both include; the floating panel keeps its toggle logic)
- Test: `tests/web/test_chat.py`

**Interfaces:**
- Produces: SSE `event: tool` with JSON `{"tool","status","rule","confirm"}` emitted before each `html` tool event.
- Produces: `_chat_inline.html` renders `#chat-log` + `#chat-form` (same ids and htmx attributes as the panel) with no toggle; the shared stream JS dispatches on `document`: `pm:chat` with `detail.step` in `sent first-text done error`, and `pm:tool` with `detail` = the parsed `tool` event.

- [ ] **Step 1: Write the failing tests** (append to `tests/web/test_chat.py`)

```python
def test_stream_emits_tool_event_as_json(chat):
    chat.use(FakeRuntime([{"type": "tool", "tool": "buy_listing", "status": "deny", "rule": "over_budget", "confirm": None}]))
    _, turn = start(chat)
    body = chat.get(f"/chat/stream/{turn}").text
    assert 'event: tool\ndata: {"tool": "buy_listing", "status": "deny", "rule": "over_budget", "confirm": null}' in body
    assert body.index("event: tool") < body.index("event: html")
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/web/test_chat.py -q`
Expected: new test FAILS (no `event: tool`)

- [ ] **Step 3: Implement**

In `stream.gen`, on `kind == "tool"`: `yield _sse("tool", json.dumps({k: e.get(k) for k in ("tool", "status", "rule", "confirm")}))` then the existing `html` yield. Create `_chat_stream_js.html` holding `function stream(el)` extended with: `es.addEventListener("tool", ev => document.dispatchEvent(new CustomEvent("pm:tool", {detail: JSON.parse(ev.data)})))`, `pm:chat` `first-text` on the first text/html event, `done` on done, `error` on error; `_chat.html` and `_chat_inline.html` both `{% include "_chat_stream_js.html" %}` inside their script and both dispatch `pm:chat {step:"sent"}` on `htmx:beforeRequest` of `#chat-form`.

- [ ] **Step 4: Run tests, lint, and a JS syntax check**

Run: `.venv/bin/python -m pytest tests/web/test_chat.py -q && .venv/bin/ruff check src tests`
Expected: PASS. Then render `/` with the `client` fixture in a one-off `python -c` and pipe the inline `<script>` contents through `node --check` (see Task 6 step 4 for the helper) — expected: no syntax error.

- [ ] **Step 5: Commit**

```bash
git add src/pokemanager/web/routes_chat.py src/pokemanager/web/templates/_chat.html src/pokemanager/web/templates/_chat_inline.html src/pokemanager/web/templates/_chat_stream_js.html tests/web/test_chat.py
git commit -m "feat(chat): tool events as SSE data and an inline chat fragment for Live"
```

---

### Task 5: Live routes, page skeleton, history fragment, nav

**Files:**
- Create: `src/pokemanager/web/routes_live.py`
- Create: `src/pokemanager/web/templates/live.html`, `_live_history.html`, `_live_lanes.html`
- Modify: `src/pokemanager/web/app.py:63` (include router), `src/pokemanager/web/templates/base.html:136-138,178` (nav link for collectors; `{% if user and user.role != "admin" and not hide_chat %}` around the floating chat), `src/pokemanager/web/templates/_arch_style.html` (lighting classes)
- Test: `tests/web/test_live.py`

**Interfaces:**
- Consumes: `history_rows` (Task 2); fragments from Tasks 3 and 4.
- Produces: `GET /live` (collector → 200 page; admin → 303 `/admin`; signed out → whatever `current_user` does today). Context: `user, next="live", hide_chat=True, rows`.
- Produces: `GET /live/history` → `_live_history.html` fragment: root `<div id="history" hx-get="/live/history" hx-trigger="every 5s [!document.hidden]" hx-swap="outerHTML">`; each row a `<button class="hx" data-id data-lane data-outcome data-steps='<json>' data-title data-did>` (admin rows: `<div class="hx muted">`, no data-steps); "Nothing yet. Upload a card or send the assistant a message." when empty.
- Produces: `_live_lanes.html`: `<svg id="lane-photo" class="lane">` and `<svg id="lane-gateway" class="lane" hidden>`; every box `<g class="node" data-node="<id>"><rect .../><text .../></g>`; `est.` tag as a `<g class="est-tag">` inside each node that can be estimated (`eventbridge stepfn req g-ddb`), shown by CSS when the node has class `est`.
- Produces: CSS in `_arch_style.html`: `.arch .node rect{transition:.25s}`, `.node.on rect`, `.node.est rect`, `.node.done rect`, `.node.allow rect`, `.node.deny rect` using `--a-accent/--a-allow/--a-deny` with `filter: drop-shadow`, `.node .est-tag{display:none}`, `.node.est .est-tag{display:block}`.

- [ ] **Step 1: Write the failing tests**

```python
from pokemanager.models import User
from pokemanager.web.auth import current_user, optional_user


def test_live_page_for_collector(client):
    t = client.get("/live").text
    assert 'id="lane-photo"' in t and 'id="lane-gateway"' in t and 'id="upload-form"' in t and 'id="chat-form"' in t
    assert 'data-next="live"' in t and 'id="chat-toggle"' not in t
    for node in ("browser", "cloudfront", "alb", "web", "s3", "eventbridge", "stepfn", "identify", "grade", "ddb", "claude", "kb",
                 "g-browser", "g-web", "runtime", "g-claude", "req", "cedar", "tool", "g-ddb", "resp", "decisions"):
        assert f'data-node="{node}"' in t


def test_live_redirects_admin(app, client):
    admin = User("adm", "adm@example.com", "admin")
    app.dependency_overrides[current_user] = lambda: admin
    app.dependency_overrides[optional_user] = lambda: admin
    r = client.get("/live", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/admin"


def test_history_fragment_empty_and_rows(client, deps):
    assert "Nothing yet" in client.get("/live/history").text
    deps.repos.decisions.record({"user_sub": "ash", "ts": 1, "tool": "buy_listing", "decision": "deny", "rule_id": "over_budget",
                                 "trusted_facts": {"listing_id": "L-1", "price_cents": 100}})
    deps.repos.decisions.record({"user_sub": "ash", "ts": 2, "tool": "admin_override", "decision": "approved", "source": "admin"})
    t = client.get("/live/history").text
    assert 'data-lane="gateway"' in t and 'data-outcome="deny"' in t and "data-steps=" in t and "Admin review" in t
    assert t.count("data-steps=") == 1 and 'hx-trigger="every 5s [!document.hidden]"' in t


def test_nav_has_live_for_collectors_only(client, client_no_auth):
    assert 'href="/live"' in client.get("/architecture").text
    assert 'href="/live"' not in client_no_auth.get("/architecture").text
```

- [ ] **Step 2: Run to verify they fail**

Run: `.venv/bin/python -m pytest tests/web/test_live.py -q`
Expected: 404s / assertion failures

- [ ] **Step 3: Implement**

- `routes_live.py`: `router = APIRouter()`; `live(request, user=Depends(current_user))` → admin redirect, else render `live.html` with `rows = history_rows(deps.repos, user.sub)`; `history(request, user=Depends(current_user))` renders `_live_history.html`. `data-steps` = `json.dumps(row["steps"])` through Jinja `|tojson` (ensure the attribute is single-quoted so the JSON's double quotes survive, or use `|tojson|forceescape` inside double quotes).
- `live.html`: extends `base.html`, includes `_arch_style.html`; left column (heading, tabs `<button class="tab sel" data-tab="photo">Add card</button>` / `data-tab="chat"`, `<section id="pane-photo">{% include "_upload_form.html" %}</section>`, `<section id="pane-chat" hidden>{% include "_chat_inline.html" %}</section>`); right column (`<div class="scroll">{% include "_live_lanes.html" %}</div>`, `{% include "_live_history.html" %}`, `<div id="trace"><h3 id="trace-title"></h3><p id="trace-did" class="muted"></p><ol id="trace-log"></ol></div>`), and a `<script>` placeholder that Task 6 fills.
- `_live_lanes.html`: build with the mockup geometry (photo `viewBox="0 0 1000 350"`, gateway `viewBox="0 0 1000 370"`; columns x = 16 184 352 520 688 856, box 128×56, rows y = 40 150 260; arrows as `<path class="edge">` with the `#ar` marker from `architecture.html`). A generator script in the scratchpad is fine; commit only the template.
- `base.html`: collector nav `...<a href="/news">News</a><a href="/live">Live</a><a href="/architecture">...`; wrap the chat include with `and not hide_chat`.
- `app.py`: `app.include_router(routes_live.router)`.

- [ ] **Step 4: Run all web tests, lint**

Run: `.venv/bin/python -m pytest tests/web -q && .venv/bin/ruff check src tests`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add src/pokemanager/web/routes_live.py src/pokemanager/web/templates/live.html src/pokemanager/web/templates/_live_history.html src/pokemanager/web/templates/_live_lanes.html src/pokemanager/web/app.py src/pokemanager/web/templates/base.html src/pokemanager/web/templates/_arch_style.html tests/web/test_live.py
git commit -m "feat(live): /live page with lane diagrams, history fragment and nav link"
```

---

### Task 6: Live controller JS — lighting, replay, tab switching

**Files:**
- Create: `src/pokemanager/web/templates/_live_js.html` (the app has no static mount, so the script lives in a template fragment included at the end of `live.html`)
- Modify: `src/pokemanager/web/templates/live.html` (include)
- Test: `tests/web/test_live.py` (presence assertions) + `node --check`

**Interfaces:**
- Consumes: `pm:upload`, `pm:chat`, `pm:tool` events (Tasks 3, 4); `htmx:afterSwap` on `#status` with `data-upload-status`; `htmx:beforeRequest`/`htmx:afterSwap` for `form[hx-post^="/confirmations/"]`; history buttons' `data-*` (Task 5).
- Produces: a `window.pmLive` object with `setLane(lane)`, `light(changes)`, `run(steps)`, `replay(button)` (for manual testing in the browser console).

- [ ] **Step 1: Add presence tests** (append to `tests/web/test_live.py`)

```python
def test_live_page_has_controller_hooks(client):
    t = client.get("/live").text
    for needle in ("pm:upload", "pm:tool", "pm:chat", "data-upload-status", "htmx:afterSwap", "window.pmLive", "/confirmations/"):
        assert needle in t
```

- [ ] **Step 2: Run to verify it fails**

Run: `.venv/bin/python -m pytest tests/web/test_live.py::test_live_page_has_controller_hooks -q`
Expected: FAIL

- [ ] **Step 3: Implement `_live_js.html`**

Behaviour (the spec's two tables are the source of truth):
- `setLane(lane)`: toggles `hidden` on the two SVGs and the two panes, `sel` on the tabs; clears all node classes, the trace title/sentence/log, and pending timers.
- `light(changes)`: for each `{node: cls}` set that node's class to `node <cls>` (empty string clears).
- `run(steps)`: clears timers and log; schedules each `[ms, changes, text]`; text lines append `<li><span class="t">x.xs</span> text</li>` to `#trace-log` with class `est|allow|deny` when the text ends with `(est.)` / contains `ALLOW` / `DENY`.
- Live photo mapping from `pm:upload` and from `#status` swaps (read `data-upload-status`; act only when it changes). Live gateway mapping from `pm:chat`/`pm:tool`, and the Confirm form path on `htmx:beforeRequest` (path starts with `/confirmations/`) then outcome from the swapped element's class (`tool ok` → allow chain, else deny). Each live run starts with `light({})` of all nodes cleared and the trace title "Live · Add card" / "Live · Assistant".
- After a live run reaches a terminal state (`ready/failed/confirmed`, `done`), trigger `htmx.trigger("#history", "load")` so the new row appears without waiting for the poll.
- History clicks: event delegation on `#history` for `button.hx[data-steps]` → `setLane(data-lane)`, set title/sentence from `data-title`/`data-did`, `run(JSON.parse(data-steps))`.
- Tab clicks → `setLane`.

- [ ] **Step 4: Syntax-check the rendered script and run tests**

Run: `sed -n '/<script>/,/<\/script>/p' src/pokemanager/web/templates/_live_js.html | sed '1d;$d' > /private/tmp/claude-503/s/076094781983/scratchpad/live.js && node --check /private/tmp/claude-503/s/076094781983/scratchpad/live.js`
Expected: no output (syntax OK). Then `.venv/bin/python -m pytest tests/web -q` → PASS.

- [ ] **Step 5: Commit**

```bash
git add src/pokemanager/web/templates/_live_js.html src/pokemanager/web/templates/live.html tests/web/test_live.py
git commit -m "feat(live): light the lanes from upload and chat events, replay history rows"
```

---

### Task 7: Docs and a manual run

**Files:**
- Modify: `CLAUDE.md` (project status: one line for the Live tab), `docs/demo-walkthrough.md` (a short "Live" step after Add card)
- Test: manual, with `.venv/bin/uvicorn` against moto is not available; use the deployed site after `cdk deploy` per `docs/runbook.md`, or `PM_LIVE=1` scenarios if they cover the web app.

- [ ] **Step 1: Full suite and lint**

Run: `.venv/bin/python -m pytest -q && .venv/bin/ruff check src tests infra`
Expected: all green

- [ ] **Step 2: Docs**

Add to `CLAUDE.md` project status: "- Live tab (`/live`, spec `docs/superpowers/specs/2026-12-05-live-trace-design.md`): Add card / Assistant on the left, the matching lane diagram lighting from upload status and chat tool events on the right, per-user replayable history (`web/live_history.py`)." Add a Live step to the walkthrough.

- [ ] **Step 3: Commit**

```bash
git add CLAUDE.md docs/demo-walkthrough.md docs/superpowers/specs/2026-12-05-live-trace-design.md docs/superpowers/plans/2026-12-05-live-trace.md
git commit -m "docs: Live tab spec, plan and walkthrough step"
```

- [ ] **Step 4: Deploy and check in a browser** (only if the user wants it deployed now)

`set -a; source .env; set +a; cdk deploy PokeManagerWeb -c budget_email=<email>` then open `/live` as frank, upload the demo photos from `demo/`, and send "buy listing …" to the assistant. Watch both lanes and the history.
