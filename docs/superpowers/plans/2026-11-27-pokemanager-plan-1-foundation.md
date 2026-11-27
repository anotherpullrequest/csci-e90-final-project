# PokeManager Plan 1: Spikes, Core and Grading — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Run the AgentCore and vision spikes. Then build and deploy layers 1–2: sign-in, photo upload → card identified → confirm → collection with values, and the grading check with worth-it math.

**Architecture:**
- **Web app:** FastAPI + Jinja + htmx on ECS Fargate, behind an ALB and CloudFront. Sign-in uses the Cognito hosted UI with PKCE. Sessions are stored in DynamoDB.
- **Photo pipeline:** the browser uploads `front.jpg`, `back.jpg`, then `manifest.json` to S3 using presigned POSTs. The `manifest.json` object triggers EventBridge → Step Functions (Identify λ → Grade λ, with a Catch to MarkFailed λ).
- **Code layout:** domain logic (matching, vision prompts, grading math) is plain Python in `src/pokemanager/`. Lambdas and the web app are thin layers over it.

**Tech Stack:** Python 3.12, FastAPI, Jinja2, htmx, Authlib, boto3 (Bedrock Converse, bedrock-agent-runtime), Pillow, httpx, pytest, moto, AWS CDK v2 (Python).

**Spec:** `docs/superpowers/specs/2026-11-27-pokemanager-design.md` (sections 3, 5.1–5.4, 6, 8 layers 1–2, 9, 10)

**Later plans:** Plan 2 = layers 3a + 3b (assistant, Gateway, interceptors, Cedar, Admin page), written after Tasks 1–2 report their findings. Plan 3 = layers 3c + 4.

## Global Constraints

- Region `us-east-1`. Load credentials with `set -a; source .env; set +a`. Never print `.env` values or commit `.env` / `*.pem`.
- Python 3.12+. Infrastructure is AWS CDK (Python) only. `cdk deploy --all` and `cdk destroy --all` must both work.
- Branch `master`; PRs target `main`. Commit messages end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Money is integer cents everywhere (`*_cents: int`).
- Grading fee default `GRADING_FEE_CENTS=2500`; shipping default `SHIPPING_CENTS=1000`. Both are config, not hard-coded.
- `est_gain = expected graded value − raw value − grading fee − shipping`, computed in code, never by the model.
- Photos live under `photos/{user_sub}/{upload_id}/front.jpg|back.jpg|manifest.json`. A user can only ever read their own uploads, items and photos.
- Card IDs are TCGdex IDs (for example `sv03.5-199`). Demo card choice is TBD until the author's photos exist. Use placeholders in `data/seed/` and replace them later.
- No photos, emails or tokens in logs.
- Bedrock model ID comes from config (`BEDROCK_MODEL_ID`). Task 2 picks the value.
- IAM roles only. No long-lived keys in containers or Lambdas. AWS Budgets alert at $50/month.

## Review Focus

1. **Unreadable photo or a card not in the catalog.** Expect the upload to end in `ready` with `best=None`, and the page to offer "pick it yourself" (catalog search). It must not crash or sit in "processing" forever. → Task 4 (`test_match_unknown_card_returns_no_best`), Task 9 (`test_identify_no_match_still_ready`).
2. **Model reply missing fields, or grade probabilities that don't sum to 1.** Expect probabilities to be normalized, and a missing tool call to raise `VisionError`. The pipeline's Catch should set the upload to `failed` with a readable message. → Task 5 (`test_identify_missing_tool_use_raises`), Task 6 (`test_grade_normalizes_probabilities`), Task 9 (`test_fail_handler_marks_failed`).
3. **No graded price for a likely grade.** Expect that grade to count at raw value, so a missing price never creates a phantom gain. → Task 7 (`test_missing_grade_price_counts_as_raw`).
4. **User A opening user B's upload, item or photo URL.** Expect 404, never the data. → Task 12 (`test_other_users_upload_is_404`), Task 13 (`test_other_users_card_is_404`).
5. **Huge, rotated, or non-JPEG phone photo.** Expect the presigned POST to reject anything over 10 MB or not `image/jpeg`/`image/png`. Expect the pipeline to fix EXIF rotation and shrink the longest side to 1568 px before calling Bedrock. → Task 5 (`test_prepare_image_resizes_and_rotates`), Task 12 (`test_presign_conditions`).

---

## File Structure

```
pyproject.toml                       deps, ruff, pytest config
src/pokemanager/
  config.py                          Settings.from_env()
  models.py                          dataclasses shared by everything
  catalog/tcgdex.py                  fetch_set()
  catalog/match.py                   match_card(), parse_collector_number()
  vision/images.py                   prepare_image()
  vision/bedrock.py                  converse_tool() — one structured-output helper
  vision/identify.py                 identify_card()
  vision/grade.py                    grade_card(), grade_range()
  grading/guide.py                   retrieve_guide()
  grading/math.py                    worth_it()
  repos/tables.py                    CatalogRepo, PricesRepo, UploadsRepo, InventoryRepo, GradingRepo, SessionsRepo
  pipeline/keys.py                   parse_manifest_key(), photo_key()
  pipeline/steps.py                  run_identify(), run_grade(), run_fail()
  pipeline/handlers.py               Lambda entry points
  identity/pre_token.py              Cognito pre-token Lambda
  web/app.py                         create_app()
  web/auth.py                        OIDC login/callback/logout, current_user()
  web/routes_collection.py           /, /cards/{item_id}
  web/routes_upload.py               /add, /uploads..., /catalog/search
  web/templates/*.html               base, collection, add, upload_status, card
data/grading_guide.md                PSA/CGC standards summary (KB source + fallback)
data/seed/prices.json                placeholder prices (replace with the author's cards)
data/seed/collections.json           misty's seeded items
scripts/seed.py                      catalog, prices, Cognito users, collections
infra/app.py                         CDK app
infra/stacks/{identity,data,pipeline,web,budget}.py
docker/lambda.Dockerfile             one image, CMD per handler
docker/web.Dockerfile
spikes/                              throwaway (Tasks 1–2), not imported by src/
docs/superpowers/spikes/2026-11-findings.md
tests/...                            mirrors src/ and infra/
```

---

### Task 1: Spike — AgentCore Gateway, interceptor, Policy, Runtime token forwarding

Throwaway work. No TDD. The deliverable is a findings document that answers each question with yes/no plus evidence (a response snippet or log line). Plan 2 is written from it.

**Files:**
- Create: `spikes/agentcore/` (boto3 scripts, Lambda code, a minimal Strands agent), `spikes/agentcore/teardown.py`
- Create: `docs/superpowers/spikes/2026-11-findings.md`

- [ ] **Step 1: Build the minimal stack with boto3.** Everything is tagged `project=pokemanager-spike`:
  - a scratch Cognito pool with one user;
  - a Gateway with a Cognito JWT authorizer;
  - one Lambda target `echo` with tool `buy_listing(listing_id: str, price_cents: int)` that returns its input plus any identity context it receives;
  - a request interceptor Lambda that overwrites `price_cents = 99999`;
  - a policy engine attached to the Gateway, with `permit` all and a forbid using `@id("over-limit")` when `context.input.price_cents > 10000`.

  Use the AWS docs (search "AgentCore Gateway interceptors", "Policy in AgentCore") for the exact APIs.
- [ ] **Step 2: Q1, does Cedar see the interceptor's overwrite?** Call `tools/call buy_listing {listing_id:"L-1", price_cents:5}` with the user's JWT. Expected: deny. If it's allowed, Cedar saw the agent's value and approach B fails. Record the full deny response.
- [ ] **Step 3: Q2, where does the deny reason surface?** Record:
  - whether the response body names the policy or `@id`;
  - whether the response interceptor runs on a denied call, and what it receives;
  - whether Policy writes decision logs (and which log group, with a sample line).
- [ ] **Step 4: Q3, can Runtime forward the user's JWT to the Gateway?** Deploy a minimal Strands agent to Runtime with JWT inbound auth and the `Authorization` header allow-listed. The agent calls the Gateway with the inbound token. Expected: `echo` (or the interceptor) sees the end user's `sub`. If it can't, try the AgentCore Identity token exchange and record which works.
- [ ] **Step 5: Q4, CDK coverage.** In a scratch venv with the latest `aws-cdk-lib`, list which of these have L2 or L1 constructs in `aws_cdk.aws_bedrockagentcore`: Gateway, Gateway target, interceptor config, Policy engine, Policy, Runtime, Memory. Record the version checked.
- [ ] **Step 6: Q5, does the response interceptor see `tools/list`?** Record whether it can filter tools/list (needed later for optional filtering).
- [ ] **Step 7: Write the findings.** Write `docs/superpowers/spikes/2026-11-findings.md`: one section per question with **Answer: yes/no**, evidence, and the consequence for Plan 2 (keep the design, or the spec section 10 fallback).
- [ ] **Step 8: Tear down and verify.** Run `python spikes/agentcore/teardown.py`. Then `aws resourcegroupstaggingapi get-resources --tag-filters Key=project,Values=pokemanager-spike` should return an empty list.
- [ ] **Step 9: Commit.**
```bash
git add spikes/agentcore docs/superpowers/spikes/2026-11-findings.md
git commit -m "spike: AgentCore interceptor, policy and token forwarding findings"
```

### Task 2: Spike — Claude vision card identification

**Files:**
- Create: `spikes/vision/try_identify.py`, `spikes/vision/samples/` (5 TCGdex card images, standing in until the author's photos exist; gitignored if large)
- Modify: `docs/superpowers/spikes/2026-11-findings.md` (add a "Vision" section)

- [ ] **Step 1: Pick the model.** Run `aws bedrock list-inference-profiles --region us-east-1` and pick the newest Claude model with image input that the account can invoke. Record the exact inference profile ID. This becomes `BEDROCK_MODEL_ID`.
- [ ] **Step 2: Test identification.** Send each sample through the Converse API with a forced tool call returning `name, set_name, collector_number, variant, confidence`. Record per image: correct (y/n), latency, input tokens.
- [ ] **Step 3: Record the results.** Add them to the findings, with the chosen model ID and any prompt wording that improved results.
- [ ] **Step 4: Commit.**
```bash
git add spikes/vision docs/superpowers/spikes/2026-11-findings.md
git commit -m "spike: Claude vision identification findings and model choice"
```

### Task 3: Project skeleton, config and shared models

**Files:**
- Create: `pyproject.toml`, `src/pokemanager/__init__.py`, `src/pokemanager/config.py`, `src/pokemanager/models.py`, `tests/test_config.py`
- Modify: `.gitignore` (add `cdk.out/`, `spikes/vision/samples/`), `CLAUDE.md` (setup, test and deploy commands; remove "no source code")

**Interfaces:**
- Produces:
  - `Settings` (frozen dataclass) with: `region: str`, `bedrock_model_id: str`, `kb_id: str | None`, `photos_bucket: str`, `table_catalog`, `table_prices`, `table_uploads`, `table_inventory`, `table_grading`, `table_sessions` (all `str`), `grading_fee_cents: int = 2500`, `shipping_cents: int = 1000`, `cognito_domain: str`, `cognito_client_id: str`, `cognito_user_pool_id: str`, `base_url: str`, `session_secret: str`.
  - `Settings.from_env() -> Settings`. Env var names are the field names upper-cased.
  - `models.py`, all frozen dataclasses:
    - `CatalogCard(card_id: str, name: str, set_id: str, set_name: str, local_id: str, set_card_count: int, image_url: str | None)`
    - `IdentifyResult(name: str, set_name: str, collector_number: str, variant: str, confidence: float)`
    - `MatchResult(best: CatalogCard | None, alternatives: list[CatalogCard])`
    - `SubScore(score: float, note: str)`, where score is 1–10
    - `GradeEstimate(centering_lr: str, centering_tb: str, centering: SubScore, corners: SubScore, edges: SubScore, surface: SubScore, grade_probabilities: dict[int, float], grade_low: int, grade_high: int, confidence: float)`
    - `CardPrices(card_id: str, raw_cents: int, psa_cents: dict[int, int])`
    - `GradingResult(expected_graded_cents: int, raw_cents: int, fee_cents: int, shipping_cents: int, est_gain_cents: int, worth_it: bool)`
    - `UploadStatus = Literal["uploaded", "identifying", "grading", "ready", "failed", "confirmed"]`
    - `Upload(user_sub: str, upload_id: str, status: UploadStatus, identify: IdentifyResult | None, best_card_id: str | None, alternative_ids: list[str], error: str | None)`
    - `InventoryItem(user_sub: str, item_id: str, card_id: str, front_key: str | None, back_key: str | None, added_at: str)`
    - `User(sub: str, email: str, role: Literal["collector", "admin"])`

- [ ] **Step 1: Write the failing tests.**
```python
def test_settings_from_env_reads_and_defaults(monkeypatch):
    for k, v in REQUIRED_ENV.items():
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert s.grading_fee_cents == 2500 and s.shipping_cents == 1000
    assert s.kb_id is None

def test_settings_missing_required_raises(monkeypatch):
    monkeypatch.delenv("PHOTOS_BUCKET", raising=False)
    with pytest.raises(KeyError):
        Settings.from_env()
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/test_config.py -v`. Expected: FAIL (import error).
- [ ] **Step 3: Write the code.** Write `pyproject.toml`:
  - runtime deps: fastapi, uvicorn[standard], jinja2, python-multipart, authlib, httpx, itsdangerous, boto3, pillow;
  - `[dev]`: pytest, moto[dynamodb,s3], ruff;
  - `[infra]`: aws-cdk-lib, constructs.

  Then write `config.py` and `models.py` exactly as listed above.
- [ ] **Step 4: Install and run the tests.** Run `python -m venv .venv && . .venv/bin/activate && pip install -e ".[dev,infra]" && pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git add pyproject.toml src tests .gitignore CLAUDE.md && git commit -m "chore: project skeleton, settings and shared models"`

### Task 4: Catalog fetch and card matching

**Files:**
- Create: `src/pokemanager/catalog/tcgdex.py`, `src/pokemanager/catalog/match.py`, `tests/catalog/test_tcgdex.py`, `tests/catalog/test_match.py`

**Interfaces:**
- Consumes: `CatalogCard`, `IdentifyResult`, `MatchResult`.
- Produces:
  - `fetch_set(set_id: str, client: httpx.Client) -> list[CatalogCard]`. Calls GET `https://api.tcgdex.net/v2/en/sets/{set_id}` and uses `cardCount.official`, `cards[].id/localId/name/image`. `image_url = image + "/high.png"`, or `None`.
  - `parse_collector_number(text: str) -> tuple[str, int | None] | None`. Strips leading zeros from the local part. `"025/165"` → `("25", 165)`, `"SWSH050"` → `("SWSH050", None)`, `""` → `None`.
  - `class CatalogIndex(Protocol)` with `by_local_id(local_id: str) -> list[CatalogCard]` and `all_cards() -> list[CatalogCard]`.
  - `match_card(ident: IdentifyResult, index: CatalogIndex) -> MatchResult`.

- [ ] **Step 1: Write the failing tests.**
```python
def test_fetch_set_maps_fields():  # httpx.MockTransport returning a 2-card set fixture
    cards = fetch_set("sv03.5", client)
    assert cards[0] == CatalogCard("sv03.5-199", "Charizard ex", "sv03.5", "151", "199", 165,
                                   "https://assets.tcgdex.net/en/sv/sv03.5/199/high.png")

def test_match_prefers_set_count_and_name():
    # index has sv03.5-199 "Charizard ex" (count 165) and sv04-199 "Other Card" (count 182)
    r = match_card(IdentifyResult("Charizard ex", "151", "199/165", "full art", 0.9), index)
    assert r.best.card_id == "sv03.5-199"
    assert [c.card_id for c in r.alternatives] == ["sv04-199"]

def test_match_leading_zeros(): ...       # "025/165" finds local_id "25"
def test_match_no_number_uses_name():     # collector_number "" → best = name ratio ≥ 0.8
    ...
def test_match_unknown_card_returns_no_best():
    r = match_card(IdentifyResult("Not A Card", "?", "999/999", "", 0.2), index)
    assert r.best is None and len(r.alternatives) <= 3
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/catalog -v`. Expected: FAIL.
- [ ] **Step 3: Implement `fetch_set` and `match_card`.** The matching rule:
```
candidates = index.by_local_id(local) if a collector number parsed, else index.all_cards()
score(c)   = name_ratio(c.name, ident.name)                     # difflib.SequenceMatcher, case-folded
           + 0.5 * name_ratio(c.set_name, ident.set_name)
           + (1.0 if total is not None and c.set_card_count == total else 0)
best       = top candidate if its name_ratio >= 0.6 (>= 0.8 when no number), else None
alternatives = the next up to 3 candidates by score (all top 3 when best is None)
```
- [ ] **Step 4: Run the tests and confirm they pass.** Run `pytest tests/catalog -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: TCGdex catalog fetch and card matching"`

### Task 5: Image preparation and identification with Claude vision

**Files:**
- Create: `src/pokemanager/vision/images.py`, `src/pokemanager/vision/bedrock.py`, `src/pokemanager/vision/identify.py`, `tests/vision/test_images.py`, `tests/vision/test_identify.py`

**Interfaces:**
- Produces:
  - `class ImageError(ValueError)`
  - `class VisionError(RuntimeError)`
  - `prepare_image(raw: bytes, max_side: int = 1568) -> bytes`. Opens with Pillow, applies `ImageOps.exif_transpose`, converts to RGB, shrinks so the longest side ≤ `max_side` (never enlarges), and returns JPEG at quality 90. Raises `ImageError` if the bytes can't be decoded.
  - `converse_tool(client, model_id: str, images: list[bytes], prompt: str, tool_name: str, schema: dict) -> dict`. Calls the Bedrock Converse API with JPEG image blocks plus text, `toolConfig` with one tool, and `toolChoice={"tool": {"name": tool_name}}`. Returns that tool call's `input`. Raises `VisionError` if no `toolUse` block is present.
  - `identify_card(front_jpeg: bytes, client, model_id: str) -> IdentifyResult`. Tool `record_card`, with all 5 fields required. `confidence` is clamped to 0–1.

- [ ] **Step 1: Write the failing tests.**
```python
def test_prepare_image_resizes_and_rotates():
    raw = jpeg_bytes(4000, 3000, exif_orientation=6)    # helper builds it with Pillow
    out = Image.open(io.BytesIO(prepare_image(raw)))
    assert out.size == (1176, 1568)                       # rotated to portrait, then shrunk

def test_prepare_image_rejects_garbage():
    with pytest.raises(ImageError):
        prepare_image(b"not an image")

def test_identify_parses_tool_use():   # fake client whose converse() returns a toolUse block
    r = identify_card(b"...", fake, "model")
    assert r == IdentifyResult("Charizard ex", "151", "199/165", "full art", 0.92)
    assert fake.last_request["toolConfig"]["toolChoice"] == {"tool": {"name": "record_card"}}

def test_identify_missing_tool_use_raises():
    with pytest.raises(VisionError):
        identify_card(b"...", fake_text_only, "model")
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/vision -v`. Expected: FAIL.
- [ ] **Step 3: Implement the three functions.** Use the prompt wording that worked in the Task 2 findings.
- [ ] **Step 4: Run the tests and confirm they pass.** Run `pytest tests/vision -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: image preparation and Claude vision card identification"`

### Task 6: Grading estimate and grading guide

**Files:**
- Create: `src/pokemanager/vision/grade.py`, `src/pokemanager/grading/guide.py`, `data/grading_guide.md`, `tests/vision/test_grade.py`, `tests/grading/test_guide.py`

**Interfaces:**
- Consumes: `converse_tool`, `VisionError`, `GradeEstimate`, `SubScore`.
- Produces:
  - `grade_range(probs: dict[int, float], coverage: float = 0.8) -> tuple[int, int]`. Adds grades in descending probability (ties broken by higher grade) until the sum ≥ `coverage`, and returns the (min, max) of the grades taken.
  - `grade_card(front_jpeg: bytes, back_jpeg: bytes, guide: str, client, model_id: str) -> GradeEstimate`. Tool `record_grade` returns `centering_lr`, `centering_tb`, four `{score, note}` objects, and `grade_probabilities` (a map of the strings "1"–"10" to numbers). The code then:
    - drops keys outside 1–10 and negative values;
    - raises `VisionError` if the remaining sum is 0;
    - normalizes the rest to sum to 1;
    - sets `grade_low` and `grade_high` from `grade_range`.
  - `retrieve_guide(query: str, kb_client, kb_id: str | None, max_chars: int = 6000) -> str`. If `kb_id` is set, calls `bedrock-agent-runtime.retrieve` and joins the top 5 passages. Otherwise it returns `data/grading_guide.md` as the fallback. Either way the result is cut to `max_chars`.
- `data/grading_guide.md`: about 1–2 pages, written in our own words, covering PSA and CGC grade definitions 1–10, centering tolerances per grade (for example PSA 10 ≈ 55/45 front, 75/25 back), and what corners, edges and surface wear look like at each grade.

- [ ] **Step 1: Write the failing tests.**
```python
def test_grade_range_covers_80_percent():
    assert grade_range({10: 0.1, 9: 0.5, 8: 0.3, 7: 0.1}) == (8, 9)

def test_grade_normalizes_probabilities():   # model returns {"9": 2, "8": 2, "11": 5, "7": -1}
    e = grade_card(b"f", b"b", "guide", fake, "m")
    assert e.grade_probabilities == {9: 0.5, 8: 0.5}
    assert (e.grade_low, e.grade_high) == (8, 9)

def test_grade_all_zero_probabilities_raises(): ...   # VisionError

def test_retrieve_guide_falls_back_to_file():
    assert "PSA 10" in retrieve_guide("centering", kb_client=None, kb_id=None)

def test_retrieve_guide_uses_kb_when_configured():   # fake kb client with 2 results
    assert retrieve_guide("q", fake_kb, "KB123") == "passage one\n\npassage two"
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/vision/test_grade.py tests/grading/test_guide.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement the three functions and write the guide.**
- [ ] **Step 4: Run the tests and confirm they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: grading estimate with Claude vision and grading guide retrieval"`

### Task 7: Worth-it math

**Files:**
- Create: `src/pokemanager/grading/math.py`, `tests/grading/test_math.py`

**Interfaces:**
- Produces: `worth_it(est: GradeEstimate, prices: CardPrices, fee_cents: int, shipping_cents: int) -> GradingResult`. `expected = round(Σ p × prices.psa_cents.get(g, prices.raw_cents))`; `gain = expected − raw − fee − shipping`; `worth_it = gain > 0`.

- [ ] **Step 1: Write the failing tests.**
```python
def test_worth_it_positive():
    r = worth_it(est({9: 0.5, 8: 0.5}), CardPrices("c", 10000, {9: 30000, 8: 15000}), 2500, 1000)
    assert (r.expected_graded_cents, r.est_gain_cents, r.worth_it) == (22500, 9000, True)

def test_not_worth_it_cheap_card():
    r = worth_it(est({9: 1.0}), CardPrices("c", 300, {9: 2000}), 2500, 1000)
    assert r.est_gain_cents == -1800 and r.worth_it is False

def test_missing_grade_price_counts_as_raw():
    r = worth_it(est({10: 0.2, 9: 0.8}), CardPrices("c", 10000, {9: 20000}), 2500, 1000)
    assert r.expected_graded_cents == 18000
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/grading/test_math.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement `worth_it`.**
- [ ] **Step 4: Run the tests and confirm they pass.** Same command. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: grading worth-it math"`

### Task 8: DynamoDB repositories

**Files:**
- Create: `src/pokemanager/repos/tables.py`, `tests/repos/test_tables.py`, `tests/conftest.py` (moto fixture that creates all six tables with the keys below)

**Interfaces:**
- Table keys (Task 10 creates the same ones):

| Table | Partition key | Sort key | Extra |
|---|---|---|---|
| catalog | `card_id` | — | GSI `by_local_id` on `local_id` |
| prices | `card_id` | — | |
| uploads | `user_sub` | `upload_id` | |
| inventory | `user_sub` | `item_id` | |
| grading | `user_sub` | `item_id` | |
| sessions | `sid` | — | TTL attribute `expires_at` |

- Produces (each class takes `(table_name: str, dynamodb_resource)` in `__init__`):
  - `CatalogRepo` (satisfies `CatalogIndex`): `put_many(cards: list[CatalogCard]) -> None`, `get(card_id) -> CatalogCard | None`, `by_local_id(local_id) -> list[CatalogCard]`, `all_cards() -> list[CatalogCard]`, `search(q: str, limit: int = 10) -> list[CatalogCard]` (case-insensitive substring on name over `all_cards()`).
  - `PricesRepo`: `put(p: CardPrices)`, `get(card_id) -> CardPrices | None`. `psa_cents` keys are stored as strings and come back as ints.
  - `UploadsRepo`: `create(user_sub, upload_id) -> Upload` (status `uploaded`), `get(user_sub, upload_id) -> Upload | None`, `set_status(user_sub, upload_id, status, error: str | None = None)`, `save_identify(user_sub, upload_id, ident: IdentifyResult, best_card_id: str | None, alternative_ids: list[str])`.
  - `InventoryRepo`: `add(item: InventoryItem)`, `get(user_sub, item_id) -> InventoryItem | None`, `list(user_sub) -> list[InventoryItem]`.
  - `GradingRepo`: `put(user_sub, item_id, est: GradeEstimate, result: GradingResult | None)`, `get(user_sub, item_id) -> tuple[GradeEstimate, GradingResult | None] | None`.
  - `SessionsRepo`: `create(data: dict, ttl_seconds: int = 28800) -> str` (returns `secrets.token_urlsafe(32)`), `get(sid) -> dict | None` (expired rows count as None), `delete(sid)`.
  - Floats are stored as `Decimal` and converted back.

- [ ] **Step 1: Write the failing tests.** One round-trip test per repo, plus:
```python
def test_inventory_list_is_per_user(repos):
    repos.inventory.add(item("ash", "u1")); repos.inventory.add(item("misty", "u2"))
    assert [i.item_id for i in repos.inventory.list("ash")] == ["u1"]

def test_catalog_by_local_id(repos): ...    # two cards with local_id "199" in different sets → both
def test_session_expired_returns_none(repos, freezer_or_monkeypatched_time): ...
def test_grading_roundtrip_preserves_probabilities(repos): ...   # {9: 0.5, 8: 0.5} survives Decimal
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/repos -v`. Expected: FAIL.
- [ ] **Step 3: Implement the repositories.**
- [ ] **Step 4: Run the tests and confirm they pass.** Run `pytest tests/repos -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: DynamoDB repositories"`

### Task 9: Pipeline steps and Lambda handlers

**Files:**
- Create: `src/pokemanager/pipeline/keys.py`, `src/pokemanager/pipeline/steps.py`, `src/pokemanager/pipeline/handlers.py`, `tests/pipeline/test_keys.py`, `tests/pipeline/test_steps.py`

**Interfaces:**
- Consumes: Tasks 4–8.
- Produces:
  - `photo_key(user_sub: str, upload_id: str, name: Literal["front.jpg", "back.jpg", "manifest.json"]) -> str`
  - `parse_manifest_key(key: str) -> tuple[str, str]`. Matches `^photos/([^/]+)/([^/]+)/manifest\.json$` and raises `ValueError` otherwise.
  - `@dataclass Deps(settings, s3, bedrock, kb, repos)`, where `repos` is a namespace with the six repos. `Deps.from_env()` builds the real clients.
  - `run_identify(user_sub, upload_id, deps) -> dict`:
    - sets status `identifying`;
    - reads `front.jpg`, runs `prepare_image`, `identify_card` and `match_card`;
    - calls `save_identify` and sets status `grading`;
    - returns `{"user_sub", "upload_id", "card_id": best_id or None}`.
  - `run_grade(user_sub, upload_id, card_id: str | None, deps) -> None`:
    - prepares both photos, runs `retrieve_guide("centering corners edges surface standards", ...)` and `grade_card`;
    - computes `worth_it` only when `card_id` is set and prices exist, otherwise `None`;
    - saves to `GradingRepo` under `item_id = upload_id` and sets status `ready`.
  - `run_fail(user_sub, upload_id, cause: str, deps) -> None`. Sets status `failed` with the error cut to 300 characters.
  - Handlers:
    - `identify_handler(event, ctx)` takes the EventBridge S3 event: `detail.object.key`.
    - `grade_handler(event, ctx)` takes the output of `run_identify`.
    - `fail_handler(event, ctx)` takes `{"user_sub", "upload_id", "error": {"Cause": str}}`.

- [ ] **Step 1: Write the failing tests.** Use moto S3 + tables, and the fake Bedrock from Task 5.
```python
def test_parse_manifest_key():
    assert parse_manifest_key("photos/abc/u1/manifest.json") == ("abc", "u1")
    with pytest.raises(ValueError):
        parse_manifest_key("photos/abc/u1/front.jpg")

def test_identify_then_grade_reaches_ready(deps):
    out = run_identify("ash", "u1", deps)
    assert out["card_id"] == "sv03.5-199"
    run_grade("ash", "u1", out["card_id"], deps)
    assert deps.repos.uploads.get("ash", "u1").status == "ready"
    est, res = deps.repos.grading.get("ash", "u1")
    assert res.est_gain_cents == 9000          # with the Task 7 fixture prices

def test_identify_no_match_still_ready(deps_unknown_card):
    out = run_identify("ash", "u1", deps_unknown_card)
    run_grade("ash", "u1", out["card_id"], deps_unknown_card)
    assert deps_unknown_card.repos.grading.get("ash", "u1")[1] is None

def test_fail_handler_marks_failed(deps):
    run_fail("ash", "u1", "VisionError: no tool use" * 50, deps)
    u = deps.repos.uploads.get("ash", "u1")
    assert u.status == "failed" and len(u.error) == 300
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/pipeline -v`. Expected: FAIL.
- [ ] **Step 3: Implement keys, steps and handlers.**
- [ ] **Step 4: Run the tests and confirm they pass.** Run `pytest tests/pipeline -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: photo pipeline steps and Lambda handlers"`

### Task 10: CDK — Identity, Data, Pipeline and Budget stacks

**Files:**
- Create: `infra/app.py`, `infra/stacks/identity.py`, `infra/stacks/data.py`, `infra/stacks/pipeline.py`, `infra/stacks/budget.py`, `cdk.json`, `docker/lambda.Dockerfile`, `src/pokemanager/identity/pre_token.py`, `tests/identity/test_pre_token.py`, `tests/infra/test_stacks.py`

**Interfaces:**
- Consumes: the table keys from Task 8, and the handlers from Task 9.
- Produces (stack outputs and properties that Task 14 reads):
  - `IdentityStack.user_pool`. Groups `collector` and `admin`; email sign-in; self sign-up off; pre-token-generation trigger.
  - `DataStack`: `tables: dict[str, dynamodb.Table]` (all on-demand, `RemovalPolicy.DESTROY`) and `photos_bucket` (EventBridge enabled, block public access, CORS POST/GET from `*` for now, tightened in Task 14, `auto_delete_objects=True`).
  - `PipelineStack`:
    - three `DockerImageFunction`s from `docker/lambda.Dockerfile` with `cmd` set to each handler, 1024 MB, 60 s timeout;
    - Step Functions `Identify → Grade`, each with a Catch (`States.ALL`, result path `$.error`) going to `MarkFailed`;
    - an EventBridge rule matching `source=aws.s3`, `detail-type=Object Created`, the bucket name, and key `{"suffix": "manifest.json"}`;
    - IAM `bedrock:InvokeModel` / `Converse`, plus `bedrock:Retrieve` if a KB is configured;
    - read access to the bucket and read/write to the tables.
  - `BudgetStack`: `CfnBudget` at $50/month, notifying at 80% actual to the email in context key `budget_email`. Deployment fails clearly if that's missing. Never hard-code the email.
  - `pre_token.handler(event, ctx)` sets `claimsOverrideDetails.claimsToAddOrOverride.role` to `"admin"` if `"admin"` is in the user's groups, else `"collector"`.

- [ ] **Step 1: Write the failing tests.**
```python
def test_pre_token_role_admin():
    out = handler(event(groups=["admin"]), None)
    assert out["response"]["claimsOverrideDetails"]["claimsToAddOrOverride"]["role"] == "admin"

def test_pre_token_role_default_collector(): ...

def test_pipeline_rule_matches_manifest_suffix(templates):
    templates.pipeline.has_resource_properties("AWS::Events::Rule", {"EventPattern": Match.object_like(
        {"detail": Match.object_like({"object": {"key": [{"suffix": "manifest.json"}]}})})})

def test_state_machine_has_catch_to_markfailed(templates): ...   # definition string contains "MarkFailed" and "States.ALL"
def test_tables_have_expected_keys(templates): ...                # uploads: user_sub HASH, upload_id RANGE; catalog GSI by_local_id
def test_budget_is_50_usd(templates): ...
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/identity tests/infra -v`. Expected: FAIL.
- [ ] **Step 3: Implement the stacks and the pre-token handler.** Wire everything in `infra/app.py` with `env=Environment(region="us-east-1")`. The KB is **not** created in this task. `KB_ID` stays unset, so grading uses the file fallback. Plan 2 adds the KB, because the assistant also needs it.
- [ ] **Step 4: Run the tests and confirm they pass.** Run `pytest tests/identity tests/infra -v && cdk synth -c budget_email=you@example.com > /dev/null`. Expected: PASS, synth exits 0.
- [ ] **Step 5: Commit.** `git commit -m "feat(infra): identity, data, pipeline and budget stacks"`

### Task 11: Seed script

**Files:**
- Create: `scripts/seed.py`, `data/seed/prices.json`, `data/seed/collections.json`, `tests/scripts/test_seed.py`

**Interfaces:**
- Consumes: `fetch_set`, `CatalogRepo`, `PricesRepo`, `InventoryRepo`.
- Produces: `python scripts/seed.py --sets sv03.5 [--sets <id> ...]`. It's safe to re-run. Table names come from the CloudFormation outputs, or `--env-from-stack`. It:
  1. fetches each set and calls `put_many`;
  2. loads `prices.json` (`{"card_id": {"raw_cents": int, "psa_cents": {"10": int, "9": int, "8": int}}}`);
  3. creates or updates Cognito users `ash@example.com` and `misty@example.com` (group `collector`) and `admin@example.com` (group `admin`), with the permanent password from env `DEMO_PASSWORD`, which is never printed;
  4. writes misty's items from `collections.json` with `front_key=None`. The UI falls back to the catalog `image_url`.
- `prices.json` starts with placeholder entries for 5 cards from `sv03.5`, including `sv03.5-199`, marked with `"_placeholder": true`. Replace them once the author's photos exist.

- [ ] **Step 1: Write the failing test.** With moto tables and a faked TCGdex transport and Cognito stub:
```python
def test_seed_is_idempotent(env):
    seed(["sv03.5"], env); seed(["sv03.5"], env)
    assert len(env.repos.catalog.all_cards()) == 2      # fixture set size
    assert env.repos.prices.get("sv03.5-199").psa_cents[10] > 0
    assert env.cognito.users_created == {"ash@example.com", "misty@example.com", "admin@example.com"}
```
- [ ] **Step 2: Run the test and confirm it fails.** Run `pytest tests/scripts -v`. Expected: FAIL.
- [ ] **Step 3: Implement `seed()` and the CLI.** Wrap Cognito `admin_create_user` + `admin_set_user_password(Permanent=True)` + `admin_add_user_to_group`, and ignore `UsernameExistsException`.
- [ ] **Step 4: Run the test and confirm it passes.** Run `pytest tests/scripts -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat: seed script for catalog, prices, demo users and collections"`

### Task 12: Web app — sign-in, layout, Collection page, Add card flow

**Files:**
- Create: `src/pokemanager/web/app.py`, `web/auth.py`, `web/routes_collection.py`, `web/routes_upload.py`, `web/templates/{base,collection,add,upload_status}.html`, `tests/web/conftest.py`, `tests/web/test_auth.py`, `tests/web/test_collection.py`, `tests/web/test_upload.py`

**Interfaces:**
- Consumes: `Settings`, the repos, `photo_key`, `worth_it`, `PricesRepo`.
- Produces:
  - `create_app(settings: Settings, deps) -> FastAPI`. Mounts Starlette `SessionMiddleware(secret_key=settings.session_secret)`, used only for the OIDC state. A module-level `asgi = create_app(Settings.from_env(), Deps.from_env())` is built lazily, only when the module runs under uvicorn, so tests that import the module don't need env vars.
  - `auth.py`:
    - Authlib OAuth client `cognito`, configured from `https://cognito-idp.{region}.amazonaws.com/{pool}/.well-known/openid-configuration`, using PKCE (`code_challenge_method="S256"`) and no client secret.
    - `GET /login` sends you to the Cognito hosted UI.
    - `GET /auth/callback` exchanges the code, then stores `{sub, email, role, access_token, id_token, refresh_token, expires_at}` with `SessionsRepo.create`. It sets cookie `pm_sid` (HttpOnly, Secure, SameSite=Lax) and redirects to `/`.
    - `GET /logout` deletes the session and redirects to the Cognito logout.
    - `current_user(request) -> User` is a dependency. With no or expired session it raises a 303 redirect to `/login`.
    - `require_admin` is used by Plan 2.
  - `GET /` renders the collection: a grid of the user's items (photo through a presigned GET for `front_key`, else the catalog `image_url`), name, set and raw value, plus a total in dollars.
  - `GET /add` renders the upload form.
  - `POST /uploads` creates a `uploads` row (`upload_id = uuid4().hex`). It returns JSON `{"upload_id", "posts": {"front.jpg": {...}, "back.jpg": {...}, "manifest.json": {...}}}` from `generate_presigned_post`, with conditions `["content-length-range", 1, 10485760]` and Content-Type `image/jpeg` or `image/png` for the photos (`application/json`, ≤ 1 KB, for the manifest), all expiring in 300 s.
  - Inline JS in `add.html` posts front, then back, then the manifest, then htmx-polls `GET /uploads/{id}/status` every 2 s.
  - `GET /uploads/{id}/status` renders `upload_status.html`:
    - **processing:** a spinner;
    - **failed:** the error plus "try again";
    - **ready:** "Looks like: {name} · {set} · {number}" with **Confirm**, the alternatives, and a **Search** box (`GET /catalog/search?q=` partial).
    - Polling stops when the status is `ready` or `failed`.
  - `POST /uploads/{id}/confirm` with form `card_id`. It rejects any `card_id` not in the catalog with 400. It adds an `InventoryItem(item_id=upload_id, front_key, back_key)` and sets status `confirmed`. If `card_id` differs from `best_card_id` and a grading estimate exists, it recomputes `worth_it` with the new card's prices and saves it. Then it redirects to `/cards/{upload_id}`.
  - Every lookup is keyed by `current_user.sub`. Another user's ID returns 404.

- [ ] **Step 1: Write the failing tests.** Use `TestClient`, moto, and override `current_user` to return `User("ash", "ash@example.com", "collector")`.
```python
def test_unauthenticated_redirects_to_login(client_no_auth):
    r = client_no_auth.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/login"

def test_collection_shows_total(client, seeded):   # 2 items, raw 10000 + 2500
    assert "$125.00" in client.get("/").text

def test_presign_conditions(client):
    body = client.post("/uploads").json()
    front = body["posts"]["front.jpg"]
    assert front["fields"]["key"] == f"photos/ash/{body['upload_id']}/front.jpg"
    assert ["content-length-range", 1, 10485760] in decode_policy(front)["conditions"]

def test_other_users_upload_is_404(client, misty_upload):
    assert client.get(f"/uploads/{misty_upload}/status").status_code == 404
    assert client.post(f"/uploads/{misty_upload}/confirm", data={"card_id": "sv03.5-199"}).status_code == 404

def test_confirm_with_alternative_recomputes_math(client, ready_upload): ...
def test_confirm_unknown_card_is_400(client, ready_upload): ...
def test_status_ready_renders_match_and_stops_polling(client, ready_upload): ...   # no hx-trigger in body
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/web -v`. Expected: FAIL.
- [ ] **Step 3: Implement the app, the auth and the routes.** Load htmx from `https://unpkg.com/htmx.org@1.9.12`. Keep CSS in `base.html`.
- [ ] **Step 4: Run the tests and confirm they pass.** Run `pytest tests/web -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(web): sign-in, collection page and add-card flow"`

### Task 13: Web app — Card / Grade page

**Files:**
- Create: `web/templates/card.html`, `tests/web/test_card.py`
- Modify: `src/pokemanager/web/routes_collection.py`

**Interfaces:**
- Consumes: `InventoryRepo.get`, `GradingRepo.get`, `CatalogRepo.get`, `PricesRepo.get`.
- Produces: `GET /cards/{item_id}` shows:
  - front and back photos (presigned GET, 300 s);
  - card name, set and raw value;
  - four sub-scores with notes, and the centering ratios;
  - "Likely PSA {low}–{high}" with the confidence;
  - the math table (expected graded value, raw value, fee, shipping, estimated gain);
  - a recommendation: **"Worth grading"** if `worth_it`, else **"Not worth grading"**, or "No price data — can't judge" if the result is None;
  - a disabled "Submit for grading" button with the hint "via assistant (coming in Plan 2)".

  It returns 404 when the item isn't the user's.

- [ ] **Step 1: Write the failing tests.**
```python
def test_card_page_shows_math_and_recommendation(client, graded_item):
    t = client.get(f"/cards/{graded_item}").text
    assert "Likely PSA 8–9" in t and "$90.00" in t and "Worth grading" in t

def test_card_page_without_prices(client, graded_item_no_prices):
    assert "No price data" in client.get(f"/cards/{graded_item_no_prices}").text

def test_other_users_card_is_404(client, misty_item):
    assert client.get(f"/cards/{misty_item}").status_code == 404
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/web/test_card.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement the route and template.**
- [ ] **Step 4: Run the tests and confirm they pass.** Run `pytest tests/web -v`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(web): card grading page"`

### Task 14: CDK — Web stack

**Files:**
- Create: `infra/stacks/web.py`, `docker/web.Dockerfile`, `tests/infra/test_web_stack.py`
- Modify: `infra/app.py`, `infra/stacks/data.py` (tighten bucket CORS to the CloudFront origin)

**Interfaces:**
- Consumes: `IdentityStack.user_pool`, `DataStack.tables`, `DataStack.photos_bucket`.
- Produces:
  - **VPC:** 2 AZs, public subnets only, no NAT *(cost)*.
  - **Fargate:** `ApplicationLoadBalancedFargateService` with 0.5 vCPU / 1 GB, desired count 1, and a public HTTP:80 ALB. Its security group allows ingress **only** from the managed prefix list `com.amazonaws.global.cloudfront.origin-facing` (use `ec2.PrefixList.from_lookup`). Container port 8000 runs `uvicorn pokemanager.web.app:asgi --host 0.0.0.0 --port 8000`, and the health check is `GET /healthz`. Add that route returning 200 in `app.py`.
  - **CloudFront:** a `Distribution` with an `HttpOrigin(alb_dns, protocol_policy=HTTP_ONLY)`, `CachePolicy.CACHING_DISABLED`, `OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER`, all methods allowed, and redirect-to-HTTPS.
  - **Cognito:** a `UserPoolDomain` with prefix `pokemanager-{account}`, and a `UserPoolClient` with no secret, the authorization-code grant, scopes `openid email profile`, callback `https://{dist.domain_name}/auth/callback`, and logout `https://{dist.domain_name}/`.
  - **Session secret:** `secretsmanager.Secret` with a generated 48-character value, injected as ECS secret `SESSION_SECRET`.
  - **Environment:** every `Settings` field, with `BASE_URL=https://{dist.domain_name}`. The task role gets read/write on the tables, read and put on the bucket (put is needed for presigned POST signing), and nothing else.
  - **Output:** `SiteUrl`.

- [ ] **Step 1: Write the failing tests.**
```python
def test_alb_ingress_only_from_cloudfront_prefix_list(t):
    t.has_resource_properties("AWS::EC2::SecurityGroupIngress", Match.object_like({"SourcePrefixListId": Match.any_value()}))
    # and no ingress rule with CidrIp 0.0.0.0/0 on the ALB security group

def test_user_pool_client_has_no_secret_and_callback(t): ...   # GenerateSecret false; CallbackURLs contains "/auth/callback"
def test_distribution_disables_caching(t): ...
def test_site_url_output(t): ...
```
- [ ] **Step 2: Run the tests and confirm they fail.** Run `pytest tests/infra/test_web_stack.py -v`. Expected: FAIL.
- [ ] **Step 3: Implement the stack and the Dockerfile.** The Dockerfile uses a `python:3.12-slim` base, installs `.` (no dev extras), and runs as a non-root user.
- [ ] **Step 4: Run the tests and synth.** Run `pytest tests/infra -v && cdk synth -c budget_email=you@example.com > /dev/null`. Expected: PASS.
- [ ] **Step 5: Commit.** `git commit -m "feat(infra): web stack with Fargate, CloudFront and Cognito client"`

### Task 15: Deploy, seed and end-to-end check of scenes 1–2

**Files:**
- Create: `docs/runbook.md` (the replication steps for the write-up: prerequisites, deploy, seed, sign in, upload, teardown)

- [ ] **Step 1: Deploy.** Run `set -a; source .env; set +a; cdk bootstrap && cdk deploy --all -c budget_email=<author's email> --require-approval never`. Expected: all stacks `CREATE_COMPLETE`, and a `SiteUrl` output.
- [ ] **Step 2: Seed.** Run `DEMO_PASSWORD=<chosen> python scripts/seed.py --sets sv03.5 --env-from-stack`. Expected: it prints counts of cards, prices and users, and no secrets.
- [ ] **Step 3: Scene 1.** Open `SiteUrl`, sign in as `ash@example.com`, and upload 3 sample images (front + back). Expected:
  - each reaches **ready** in under 60 s;
  - the identified card is correct, or correct after one pick from the alternatives;
  - after confirming, the collection shows 3 cards and a total.
- [ ] **Step 4: Scene 2.** Open a card. Expected: scores, "Likely PSA x–y", the math table, and a recommendation.
- [ ] **Step 5: Failure path.** Upload a non-card image. Expected: **ready** with no match and the search box, or **failed** with a readable message. Never stuck on processing.
- [ ] **Step 6: Isolation check.** Sign in as `misty@example.com` and open ash's `/cards/{id}` URL. Expected: 404.
- [ ] **Step 7: Write the runbook.** Write `docs/runbook.md` with the exact commands from Steps 1–2, plus `cdk destroy --all` for teardown.
- [ ] **Step 8: Tear down if you're stopping for the day.** Run `cdk destroy PokeManagerWeb`. The other stacks cost almost nothing while idle.
- [ ] **Step 9: Commit.** `git add docs/runbook.md && git commit -m "docs: deployment runbook for layers 1-2"`
