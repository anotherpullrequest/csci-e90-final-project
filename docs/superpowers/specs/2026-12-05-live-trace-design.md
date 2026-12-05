# Live trace tab — design

**Date:** 2026-12-05 · **Status:** approved by Al in conversation; mockup at
https://claude.ai/artifact/8qgY5zvBrBHPN7XBWj5cU1 (Design canvas, dark, one lane at a time, with history).

## Intent

A `/live` tab where a signed-in collector uses the app on the left (Add card, or the Assistant) and, on the
right, the architecture for that action lights up service by service as the request travels through AWS.
Below the diagram, a transaction history lists what this user has done; clicking a row swaps the diagram to
that transaction's lane and replays its path, with a plain "what it did" line and a step log.

**Why:** the final-project demo. The grader sees Bedrock, the photo pipeline and the AgentCore Gateway doing
real work, on the same screen as the action that triggered it. It is also the easiest way to explain the
governed-purchase path (deny, confirm, allow) in the video.

## Goals

- Add card and Assistant work on `/live` exactly as they do on `/add` and in the chat panel; nothing is a
  simulation. A card added on `/live` is a real upload; a purchase is a real Gateway call.
- The photo lane lights from real signals: the browser's own upload steps and the upload's `status` changes
  (`uploaded` → `identifying` → `grading` → `ready|failed`).
- The Gateway lane lights from real signals: the chat stream's tool events (tool, allow/deny/error, rule,
  confirm) plus text streaming (Runtime and Claude active).
- Hops with no live signal (S3 → EventBridge → Step Functions; request interceptor → DynamoDB facts → Cedar)
  glow like the rest, on a short timer after the previous real signal, and carry a small `est.` tag.
- A per-user transaction history (uploads + Gateway decisions), newest first, each row replayable.
- Dark and light theme follow the site theme (the site already has both; the mockup shows dark).
- The regular `/add` page and the floating chat panel stay as they are. `/add` gets a "Watch it travel" link
  to `/live`.
- Confirming an identified card on `/live` stays on `/live`: the status fragment's Confirm form swaps in place
  to an "Added · Open the card" panel (status `confirmed`), so the last hop lights and the history row updates.

## Non-goals

- Per-hop timestamps from the pipeline or the Gateway (no Lambda/CDK changes).
- An all-users view: the admin feed already does that. `/live` is per signed-in collector. Admins have no
  Add card page and no assistant chat (admin-console design, non-goals), so they get no Live link and
  `/live` redirects them to `/admin` like `/` does.
- Lighting the daily jobs, the Knowledge Base ingestion, or the admin console path.
- Clickable drawers on the Live diagrams (the Architecture tab has those).

## Anti-goals

- Faking a hop as live when it is estimated. Every estimated hop keeps its `est.` tag; the step log says
  "(est.)".
- Duplicating the upload script or the chat script. One copy each, shared with `/add` and the chat panel.

## Constraints

- No new AWS resources. New reads only: uploads by user, decisions by user (both already partitioned by
  `user_sub`).
- Diagrams are inline SVG in a Jinja template, like `architecture.html`, with one `data-node` id per box.
  Lane switching, lighting and the step log are plain JS, no framework; htmx stays for polling and chat.
- Tests: FastAPI TestClient for routes and fragments (as `tests/web/test_upload.py`, `test_chat.py`);
  pure-Python tests for the history builder and the "what it did" sentence.

## Approaches considered

1. **Client-driven lighting from existing signals** — the page's own upload script and the chat stream's
   tool events, plus the existing status polling. No backend change beyond small JSON/data additions.
   *Picked.* Cheapest and truthful where signals exist; the gaps are sub-second hops.
2. **Per-hop events written by each Lambda and streamed by SSE** — exact timing for every box. Rejected:
   pipeline + CDK changes and a redeploy before submission for a result that looks the same on screen.
3. **Reuse the full architecture SVG, both lanes, dimmed** — rejected after the mockup: too wide for half a
   screen; one lane at a time reads better.

## The page

`GET /live` (signed in; collector or admin). Layout: a two-column flex row that stacks on narrow screens.

**Left column**
- Heading "Live trace" + one-line explanation.
- Tabs **Add card** and **Assistant** (buttons; `aria-selected`; `?tab=` query not needed).
- Add card: the same form and status panel as `/add`, included from a shared fragment
  `_upload_form.html` (form, `#status`, and the upload script). The script fires DOM events the page
  listens to (below).
- Assistant: the chat log and form from a shared fragment `_chat_inline.html` (the log + form + stream
  function from `_chat.html`, without the floating toggle). The page does **not** also include the floating
  chat panel, to avoid two logs on one page.

**Right column**
- Diagram box: two inline SVGs, `#lane-photo` and `#lane-gateway`, one visible at a time (`hidden`
  attribute). Same boxes and arrows as the mockup:
  - photo: `browser, cloudfront, alb, web, s3, eventbridge, stepfn, identify, grade, ddb, claude, kb`
  - gateway: `g-browser, g-web, runtime, g-claude, req, cedar, tool, g-ddb, resp, decisions`
  Each box `<g data-node="...">`. Classes: `on` (blue glow), `est` (glow + `est.` tag), `done`, `allow`,
  `deny`. Styles live in `_arch_style.html` (extend it) so both themes work.
- History panel: `#history`, an htmx fragment `GET /live/history` (polls every 5 s while the page is
  open, like the admin feed), newest first, up to 30 rows.
- "What it did" panel: `#trace` with the selected transaction's title and sentence, then the step log
  (`<ol>`), filled by JS.

### Lighting the photo lane (live)

The shared upload script dispatches `pm:upload` CustomEvents on `document` with `detail.step`:
`presign` (before `POST /uploads`), `presigned` (after), `s3` (each file posted; `detail.name`),
`uploaded` (all three posted, `detail.upload_id`), `error`. The Live page maps:

| event / status           | boxes                                                     |
|--------------------------|-----------------------------------------------------------|
| presign                  | browser on, cloudfront on, alb on, web on (staggered 150ms)|
| presigned                | those → done                                              |
| s3                       | s3 on                                                     |
| uploaded                 | s3 done; after 300 ms eventbridge **est**; after 600 ms stepfn **est** |
| status `identifying`     | eventbridge/stepfn done, identify on, claude on           |
| status `grading`         | identify done, grade on, kb on, claude on                 |
| status `ready`           | grade/kb/claude done, ddb on, then web on → browser on    |
| status `failed`          | identify/grade done, ddb **deny**, browser on             |

Status comes from the existing poll: `upload_status.html` gains `data-upload-status="{{ upload.status }}"`
on its root panel, and the page watches `htmx:afterSwap` on `#status` to read it. No new endpoint.

**Staying on `/live` after Confirm.** The shared upload script reads an optional `data-next` attribute on the
form (`/live` sets `data-next="live"`) and appends `?next=live` to the status URL. The status fragment
carries `next` through its self-poll URL, its "Try again" link (`/live` instead of `/add`) and a hidden
`next` field on every Confirm form. `POST /uploads/{id}/confirm` with `next=live` returns the status
fragment (now `confirmed`: "Added. Open the card.") with 200 instead of the 303 to `/cards/{id}`; the form
uses `hx-post` + `hx-target="#status"` only in that mode. Without `next`, behaviour is unchanged.

### Lighting the gateway lane (live)

`routes_chat.stream` emits one extra SSE event per tool call, `event: tool`, with JSON
`{"tool","status","rule","confirm"}` right before the existing `html` event. The inline chat fragment's
stream function re-dispatches it as `pm:tool` on `document`; it also dispatches `pm:chat` with
`detail.step` = `sent` (form submit), `first-text` (first text event), `done`. The Live page maps:

| event                       | boxes                                                                 |
|-----------------------------|-----------------------------------------------------------------------|
| sent                        | g-browser on, g-web on, runtime on (staggered)                        |
| first-text (no tool yet)    | g-claude on                                                           |
| tool (any)                  | g-claude done; req **est**; +300 ms g-ddb **est**; +600 ms cedar `allow`/`deny`/`deny` for error; then: |
| tool allow                  | tool on, g-ddb on, resp on, decisions allow                           |
| tool deny / confirm         | resp on, decisions deny                                               |
| done                        | runtime done, g-web done, g-browser on                                |

Clicking Confirm in the chat (the existing `hx-post="/confirmations/..."`) is a web-app call, not a chat
turn; the page lights `g-browser → g-web → req → g-ddb → cedar allow → tool → g-ddb → resp → decisions`
on `htmx:beforeRequest`/`htmx:afterRequest` for that form, with the outcome read from the swapped
fragment (`.tool.ok` vs `.tool.deny`).

### History

`GET /live/history` (fragment). `web/live_history.py` builds rows from:
- `repos.uploads.list(user_sub)` (new: query the partition) → kind `Upload`, title from the catalog best
  match or "unmatched photo", outcome = status, `did` sentence, lane `photo`, `at` = `created_at`.
- `repos.decisions.recent(user_sub, limit)` (new public method over `_user_rows`) → kind = tool label,
  title from `trusted_facts` (listing/card/order id and amount when present), outcome
  `ALLOW`/`DENY`/`ERROR`, `did` sentence, lane `gateway`, `at` = `ts`. Stash rows are excluded.
- `admin_override` rows (return exceptions, `decision` `approved`/`declined`, `source` `admin`) are shown
  as kind "Admin review", outcome `APPROVED`/`DECLINED`, sentence "An admin approved/declined your return
  exception · refund {amount}" when the row carries one, lane `gateway`, **not replayable** (no Gateway call
  happened; the row has no steps and no click handler).

Merged and sorted by `at` desc, limit 30. The "what it did" sentence, `describe(row)`:
- upload ready: "Identified as {name} · {set} #{number} · est. PSA {n} · worth grading: yes/no"
  (grading row if present), failed: "Could not match the photos · {error}", confirmed: "Added to the
  collection as {name}".
- decision allow: "{Tool label} · {amount if any} · allowed"; deny: "Denied by {rule-id} · {one clause per
  rule from RULE_TEXT}"; with `source == "confirm"`: "You confirmed · allowed".

Each row carries `data-lane`, `data-steps` (JSON list of `[ms, {node: class}, text]` built server-side by
`replay_steps(row)` from the same table as above, with fixed stagger timings) so a click replays without
another request. The row currently in flight (an upload still `identifying`/`grading`) shows a spinner
pill.

### Replay

Clicking a history row: stop any running timers, switch tab + lane to the row's lane, clear the log,
set the "what it did" title and sentence, then run its steps on timers. Replay never touches the left
column's form or chat.

### Nav and links

- Nav gains **Live** between News and Architecture for collectors only; admins get no Live link (the page redirects them to /admin).
- `/add` gets a muted link "Watch it travel on the Live tab →" under the form.

## Decided details

- Timings for estimated hops: 300 ms stagger. Glow transition 250 ms. Classes clear when a new live action
  starts or a replay starts.
- "done" keeps a faint tint so the path stays visible after the run; the run never auto-clears.
- Light and dark colours come from `_arch_style.html` variables (`--a-accent`, `--a-allow`, `--a-deny`).
- The history fragment polls every 5 s only while the tab is visible (`hx-trigger="every 5s [!document.hidden]"`).
- History rows for an upload use the upload id as `id`; decisions use `sk`.

## Reviewer round (builder check, 2026-12-05)

Three questions came back; all settled here as the author's calls:
1. Confirm on `/live` navigated away → stays in place via `next=live` (above).
2. Admins → no Live link; `/live` redirects admins to `/admin`.
3. `admin_override` rows → shown as "Admin review", not replayable.

## Left to the builder

- Exact SVG geometry (follow the mockup proportions; 1000×350 photo, 1000×370 gateway, scrollable box).
- How the upload script is shared: a Jinja include with the script inside the fragment is fine.
- Test fixtures for history: seed two uploads and three decisions for `ash`, assert order, lanes,
  sentences and that a `misty` row never appears.
