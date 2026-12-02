# Front Page Refresh and Header Sign-in Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Live Pokémon news, "coming soon" drops and nearby card shops on the front page, card-image graphics, and a header sign-in dropdown.

**Architecture:** A daily Lambda parses two RSS feeds and an Overpass shop query into a new `frontpage` DynamoDB table. The landing page reads only that table, plus the catalog for top cards. `/nearby` does an on-demand Overpass lookup for opt-in geolocation. `POST /auth/password` does Cognito `USER_PASSWORD_AUTH` and reuses the session-creation code factored out of the hosted-UI callback.

**Tech Stack:** Python 3.12, FastAPI, Jinja, htmx 1.9.12, httpx, boto3, PyJWT, moto, CDK (Python).

**Spec:** `docs/superpowers/specs/2026-12-02-front-page-design.md`

## Global Constraints

- No network calls in tests: fake httpx with `httpx.MockTransport`; fake Cognito by monkeypatching the client
  method; RSS fixtures live in `tests/fixtures/`.
- User-Agent for outside requests: `PokeManagerDemo/1.0`. No personal details are sent.
- Never log passwords, tokens or `/nearby` coordinates.
- A source failure leaves its previous `frontpage` row untouched.
- Feed URLs:
  - `https://news.google.com/rss/search?q=pokemon+tcg&hl=en-US&gl=US&ceid=US:en`
  - `https://pokemonblog.com/feed/`
- Boston: `42.3601, -71.0589`. Shop radius 10000 m, up to 8 shops. News: newest 12. Drops: newest 6.
- Drops regex (case-insensitive, word-ish):
  `release|releases|prerelease|pre-release|restock|launch|coming|preorder|pre-order|drop`
- `/nearby` limit: 30 requests per minute per key. The key is the last entry of `X-Forwarded-For`, else the client
  host.
- Schedule: 06:15 UTC daily, `retry_attempts=0`, timeout 2 minutes.
- No new front-end libraries. Match the existing `base.html` CSS tokens. No horizontal page scroll at phone width.

## Review Focus

- A malformed or HTML (non-XML) feed body must not crash the job or wipe the stored row. Test:
  `test_refresh_keeps_previous_row_on_bad_feed` (Task 2).
- Feed titles containing HTML or entities (`&amp;`, `<b>`) render as plain text, not markup. Test:
  `test_parse_rss_strips_html` (Task 1); Jinja autoescape covers the rest.
- `/nearby` with out-of-range or non-numeric lat/lon gives a 400 fragment, not a 500 or an Overpass call. Test:
  `test_nearby_rejects_bad_coords` (Task 3).
- An open redirect through the sign-in `next` value (`//evil.com`, `https://evil.com`) falls back to `/`. Test:
  `test_password_next_rejects_offsite` (Task 4).
- A front page with an empty `frontpage` table still renders 200 with the empty-state copy. Test:
  `test_landing_empty_state` (Task 3).

---

### Task 1: Feed and shop parsers

**Files:**
- Create: `src/pokemanager/frontpage/__init__.py`, `src/pokemanager/frontpage/feeds.py`,
  `src/pokemanager/frontpage/shops.py`
- Create: `tests/frontpage/__init__.py`, `tests/frontpage/test_feeds.py`, `tests/frontpage/test_shops.py`
- Create: `tests/fixtures/google_news.xml`, `tests/fixtures/pokemonblog.xml` (small hand-trimmed RSS samples, 3–4
  items each, one with `&lt;b&gt;` in the title, one duplicate title, one drop-ish title)

**Interfaces:**
- Produces:
  - `NewsItem = dict` with keys `title, url, source, published` (ISO 8601 UTC string).
  - `feeds.parse_rss(xml: bytes, default_source: str) -> list[dict]`
  - `feeds.merge_news(*lists, limit=12) -> list[dict]`: dedupe by casefolded title, newest first.
  - `feeds.pick_drops(news, limit=6) -> list[dict]`
  - `feeds.FEEDS: list[tuple[str, str]]`: (url, default_source).
  - `feeds.fetch_news(client: httpx.Client) -> list[dict]`: raises `FeedError` if every feed fails.
  - `shops.BOSTON = (42.3601, -71.0589)`
  - `shops.shops_near(lat: float, lon: float, client: httpx.Client, radius_m=10000, limit=8, timeout=20) -> list[dict]`:
    keys `name, lat, lon, distance_km, address, osm_url`. Raises `ShopsError` on HTTP or parse failure.

- [ ] **Step 1: Write the failing tests**

```python
def test_parse_rss_google_source_tag():  # source from <source>, url from <link>, published ISO
    items = parse_rss(read("google_news.xml"), "Google News")
    assert items[0]["source"] != "Google News" and items[0]["url"].startswith("https://")
    assert items[0]["published"].endswith("+00:00")

def test_parse_rss_strips_html():
    assert all("<" not in i["title"] and "&lt;" not in i["title"] for i in parse_rss(read("google_news.xml"), "G"))

def test_parse_rss_bad_xml_raises():
    with pytest.raises(FeedError): parse_rss(b"<html>nope", "x")

def test_merge_news_dedupes_and_sorts():
    out = merge_news(parse_rss(read("google_news.xml"), "G"), parse_rss(read("pokemonblog.xml"), "PokemonBlog"))
    assert len({i["title"].casefold() for i in out}) == len(out)
    assert [i["published"] for i in out] == sorted((i["published"] for i in out), reverse=True)

def test_pick_drops_matches_keywords():
    news = [{"title": "Prismatic restock hits stores", "published": "2026-12-01T00:00:00+00:00"},
            {"title": "Player wins regional", "published": "2026-12-01T00:00:00+00:00"}]
    assert [d["title"] for d in pick_drops(news)] == ["Prismatic restock hits stores"]

def test_fetch_news_one_feed_down_still_returns():  # MockTransport: blog 500, google ok
def test_fetch_news_all_down_raises():               # both 500 -> FeedError

def test_shops_near_sorts_by_distance_and_skips_unnamed():
    # MockTransport returns Overpass JSON: 3 elements (one unnamed, one way with "center")
    out = shops_near(*BOSTON, client)
    assert [s["name"] for s in out] == ["Near Games", "Far Comics"]
    assert out[0]["distance_km"] < out[1]["distance_km"]
    assert out[0]["osm_url"].startswith("https://www.openstreetmap.org/")

def test_shops_near_error_raises():  # 504 -> ShopsError
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/frontpage -q`. Expected: FAIL, ImportError.
- [ ] **Step 3: Implement.**
  - Parse with stdlib `xml.etree.ElementTree` (no DTD/entity expansion beyond the builtins). Any `ParseError`
    becomes `FeedError`.
  - Dates with `email.utils.parsedate_to_datetime`. Strip HTML with `html.unescape` plus a tag regex.
  - Distance by haversine. The address is `addr:street` plus `addr:housenumber` when present.
  - Overpass: POST `https://overpass-api.de/api/interpreter`, query
    `[out:json][timeout:15];nwr["shop"~"^(games|collector|toys|comics)$"]["name"](around:R,LAT,LON);out center 40;`.
- [ ] **Step 4: Run** the same tests. Expected: PASS.
- [ ] **Step 5: Commit** `feat: RSS and Overpass parsers for the front page`

### Task 2: Frontpage table, repo and daily job

**Files:**
- Modify: `src/pokemanager/repos/tables.py`: add the `"frontpage": ("kind", None, {}, None)` spec, a
  `FrontPageRepo`, and register it in `build_repos`.
- Create: `src/pokemanager/frontpage/refresh.py`
- Modify: `src/pokemanager/pipeline/handlers.py`: add `refresh_front_page_handler`.
- Modify: `infra/stacks/pipeline.py`: add the Lambda and the schedule.
- Modify: `scripts/seed.py`: add `frontpage` to TABLES. `--demo` also calls `refresh_front_page`, catching and
  printing errors.
- Modify: `docs/runbook.md`: after deploy, run
  `aws lambda invoke --function-name <RefreshFrontPage name from stack output> /dev/null`.
- Test: `tests/frontpage/test_refresh.py`, `tests/infra/test_pipeline_stack.py` (add to it, or create it if
  missing).

**Interfaces:**
- Consumes: Task 1 functions.
- Produces:
  - `repos.frontpage.get(kind: str) -> dict | None`, returning `{"kind", "items", "fetched_at"}`.
  - `repos.frontpage.put(kind: str, items: list[dict], fetched_at: int) -> None`
  - `refresh.refresh_front_page(repos, client: httpx.Client, now: int) -> dict`, which returns counts or
    `"failed"` per kind, with kinds `news`, `drops`, `shops#boston`.
  - The CDK output `RefreshFrontPageName`.

- [ ] **Step 1: Write the failing tests**

```python
def test_refresh_writes_all_three_rows(repos):  # MockTransport serving fixtures + overpass json
    r = refresh_front_page(repos, client, now=1764633600)
    assert repos.frontpage.get("news")["items"] and repos.frontpage.get("shops#boston")["items"]
    assert repos.frontpage.get("news")["fetched_at"] == 1764633600

def test_refresh_keeps_previous_row_on_bad_feed(repos):
    repos.frontpage.put("news", [{"title": "old"}], 1); repos.frontpage.put("drops", [{"title": "oldd"}], 1)
    r = refresh_front_page(repos, all_feeds_return_html_client, now=2)
    assert repos.frontpage.get("news")["items"] == [{"title": "old"}] and r["news"] == "failed"
    assert repos.frontpage.get("drops")["items"] == [{"title": "oldd"}]

def test_refresh_shops_failure_does_not_block_news(repos):  # overpass 504, feeds ok
    r = refresh_front_page(repos, client, now=3)
    assert r["shops#boston"] == "failed" and repos.frontpage.get("news")

def test_refresh_empty_drops_keeps_previous(repos):  # no drop-ish titles -> drops row untouched

# infra
def test_front_page_refresh_scheduled(template):
    template.has_resource_properties("AWS::Scheduler::Schedule", {"ScheduleExpression": "cron(15 6 * * ? *)"})
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/frontpage tests/infra -q`. Expected: the new tests fail.
- [ ] **Step 3: Implement.** The handler mirrors `refresh_prices_handler`, with a `httpx.Client` carrying the UA
  header. Infra:
  - the same image helper, handler `refresh_front_page_handler`, 512 MB, 2-minute timeout, `retry_attempts=0`;
  - `grant_read_write_data` on `tables["frontpage"]` only;
  - Scheduler cron minute 15, hour 6;
  - `CfnOutput` `RefreshFrontPageName`.

  The Data stack builds tables from TABLE_SPECS, and Web grants every table, so check that both pick up
  `frontpage` with no further edits. If either doesn't, add it there.
- [ ] **Step 4: Run** the full suite, `.venv/bin/python -m pytest -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: frontpage table and daily news/shops refresh`

### Task 3: Landing page sections and `/nearby`

**Files:**
- Create: `src/pokemanager/web/routes_home.py`: move the `/` route here from wherever it lives today (find it
  with grep) and add `/nearby`.
- Create: `src/pokemanager/web/templates/_shops.html`
- Modify: `src/pokemanager/web/templates/landing.html`, `base.html` (styles only), `web/app.py` (router)
- Test: `tests/web/test_home.py`

**Interfaces:**
- Consumes: `repos.frontpage.get`, `shops.shops_near`, `shops.BOSTON`.
- Produces:
  - `top_cards(repos, n=8) -> list[CatalogCard]`: highest `raw_cents` cards with `image_url`, cached for 600 s in
    process.
  - `GET /nearby?lat=&lon=` returns the `_shops.html` fragment.
  - The Jinja filter `ago(iso: str) -> str`, giving "just now", "5 hours ago" or "3 days ago".

- [ ] **Step 1: Write the failing tests**

```python
def test_landing_shows_news_drops_shops_and_cards(client_no_auth, deps):
    deps.repos.frontpage.put("news", [{"title": "Big News", "url": "https://x/1", "source": "PokemonBlog",
                                      "published": "2026-12-01T00:00:00+00:00"}], 1764633600)
    deps.repos.frontpage.put("drops", [{"title": "Set releases Friday", ...}], 1764633600)
    deps.repos.frontpage.put("shops#boston", [{"name": "Comic Stop", "distance_km": 1.2, ...}], 1764633600)
    html = client_no_auth.get("/").text
    for s in ("Big News", "Set releases Friday", "Comic Stop", "https://img/199/high.png", 'rel="noopener"'):
        assert s in html
    assert "Use my location" in html

def test_landing_empty_state(client_no_auth):
    r = client_no_auth.get("/"); assert r.status_code == 200 and "News is on its way" in r.text

def test_top_cards_skips_cards_without_image(deps):  # Pikachu has no image
def test_nearby_returns_fragment(client_no_auth, monkeypatch):  # patch shops_near; assert rounded coords passed
    # (42.36, -71.06) for lat=42.3612345, lon=-71.0598765
def test_nearby_rejects_bad_coords(client_no_auth):  # lat=abc, lat=95 -> 400, shops_near not called
def test_nearby_failure_keeps_boston_note(client_no_auth, monkeypatch):  # ShopsError -> 200 with "couldn't"
def test_nearby_rate_limited(client_no_auth, monkeypatch):  # 31st call in a minute -> 429
def test_ago_filter():  # "3 days ago" etc
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/web/test_home.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - `/nearby` calls `shops_near` with `timeout=6` through a module httpx client, and does not log coordinates.
  - The rate limiter is an in-process dict of deques keyed as in Global Constraints.
  - The "Use my location" button uses a small inline script: `navigator.geolocation.getCurrentPosition`, then
    `htmx.ajax('GET', '/nearby?lat=..&lon=..', '#shops')`. On an error callback it shows "Showing Boston".
  - The card strip uses `overflow-x: auto` inside its own container.
  - Keep the existing hero copy and the feature panels below the new sections.
  - Signed-in users see the same sections.
- [ ] **Step 4: Run** the full suite. Expected: PASS.
- [ ] **Step 5: Commit** `feat: front page news, drops, nearby shops and card strip`

### Task 4: Header sign-in dropdown

**Files:**
- Modify: `src/pokemanager/web/auth.py`
- Modify: `src/pokemanager/web/templates/base.html` (the header at lines ~96–97, plus panel styles)
- Create: `src/pokemanager/web/templates/_signin_error.html`
- Modify: `src/pokemanager/gateway/jwt_verify.py`: add `verify_id_token`.
- Modify: `infra/stacks/web.py:69`: `auth_flows=cognito.AuthFlow(admin_user_password=True, user_password=True)`.
- Modify: `landing.html`: the hero button opens the same dropdown.
- Test: `tests/web/test_auth.py` (extend), `tests/gateway/test_jwt_verify.py` (extend), `tests/infra/` (web stack
  assertion)

**Interfaces:**
- Consumes: `same_origin` from `web/routes_actions.py` (move it to a shared helper if importing it would cycle).
- Produces:
  - `verify_id_token(token, *, region, user_pool_id, client_id, jwks=None) -> dict`: checks the signature,
    issuer, `aud == client_id` and `token_use == "id"`.
  - `_start_session(request, tokens: dict, claims: dict, next_path: str = "/") -> RedirectResponse | Response`
  - `safe_next(value: str | None) -> str`: allows only paths starting with a single `/`, with no `//` and no
    backslash; anything else gives `/`.
  - `POST /auth/password` (form fields `email`, `password`, `next`).
  - The Cognito call goes through `app.state.cognito_idp` (a boto3 `cognito-idp` client, created lazily) so tests
    can swap it.

- [ ] **Step 1: Write the failing tests**

```python
def test_password_signin_sets_session_and_hx_redirect(client_no_auth, app, fake_idp):
    # fake_idp.initiate_auth returns AuthenticationResult with tokens; verify_id_token patched -> claims role=admin
    r = client_no_auth.post("/auth/password", data={"email": "a@x", "password": "pw", "next": "/collection"},
                            headers={"Origin": BASE, "HX-Request": "true"})
    assert r.headers["HX-Redirect"] == "/collection" and "pm_sid" in r.cookies
    assert deps.repos.sessions.get(r.cookies["pm_sid"])["role"] == "admin"

def test_password_wrong_password_generic_message(...):  # NotAuthorizedException -> "Email or password is incorrect"
def test_password_unknown_user_same_message(...):        # UserNotFoundException -> identical body
def test_password_challenge_points_to_hosted_page(...):  # ChallengeName NEW_PASSWORD_REQUIRED -> link /login
def test_password_throttled(...):                        # TooManyRequestsException -> "Too many attempts"
def test_password_requires_same_origin(...):             # Origin evil -> 403, idp not called
def test_password_next_rejects_offsite(...):             # next=//evil.com and https://evil.com -> HX-Redirect "/"
def test_password_not_logged(caplog, ...):               # "pw-secret" not in caplog.text
def test_callback_still_redirects_home(...)               # existing behavior via _start_session
def test_header_has_signin_dropdown(client_no_auth):     # "<details" and 'action="/auth/password"' and 'href="/login"'
def test_verify_id_token_rejects_access_token(rsa_key):  # token_use=access -> PermissionError
def test_web_client_allows_user_password(template):      # ExplicitAuthFlows contains ALLOW_USER_PASSWORD_AUTH
```

- [ ] **Step 2: Run** `.venv/bin/python -m pytest tests/web/test_auth.py tests/gateway tests/infra -q`.
  Expected: the new tests fail.
- [ ] **Step 3: Implement.**
  - Call `initiate_auth(AuthFlow="USER_PASSWORD_AUTH", ClientId=..., AuthParameters={"USERNAME": email,
    "PASSWORD": password})`. Run it via `starlette.concurrency.run_in_threadpool`.
  - Compute `expires_at` as now plus `ExpiresIn`.
  - The role comes from `claims.get("role")`, exactly as in the callback.
  - Errors return status 200 with the `_signin_error.html` fragment, which htmx swaps into the panel.
  - The panel opens and closes through `<details>`, and a few lines of JS close it on Esc or an outside click.
  - The ECS task role needs no new IAM, because `InitiateAuth` is a public API.
- [ ] **Step 4: Run** the full suite and `ruff check src tests infra`. Expected: PASS and clean.
- [ ] **Step 5: Commit** `feat: header sign-in dropdown with Cognito password auth`

### Task 5: Deploy and verify live

- [ ] Run `cdk diff` for Data, Pipeline and Web. Expected: a new table, Lambda and schedule; the client auth flow
  changes; Web reads the new table env. No replacements of stateful resources.
- [ ] Deploy Data, Pipeline and Web (the runbook order), then invoke `RefreshFrontPage`. Expected: the response
  counts show news > 0, and the shops count is > 0 or `failed` (Overpass busy). If shops failed, retry once later.
- [ ] Open the site, signed out. Check that news, drops, shops and the card strip show, "Use my location" works
  and the dropdown signs in as frank. Then sign in as admin and check the Admin link appears.
- [ ] Update the `CLAUDE.md` status line and the memory file. Commit `docs: front page live`.
