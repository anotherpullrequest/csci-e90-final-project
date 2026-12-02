# Front page refresh and header sign-in: design

Status: draft for approval, 2026-12-02.

## Intent

The landing page today is text only: a hero, three feature panels and a "Sign in" button that goes to the Cognito
hosted page. For the class demo, the front page should feel alive and Pokémon-flavored:

- Pokémon graphics.
- Latest Pokémon news, live.
- "Drops coming soon in your area": upcoming releases plus card shops near the visitor. Boston is the default; the
  visitor may opt in to their own location.
- Sign-in as a dropdown in the header instead of a separate page.

It's a demo site (see the parent design), so the content must not break or embarrass on camera.

## Goals and non-goals

- Goals: live content refreshed daily, a fast front page that never waits on outside sites, and a sign-in that
  never leaves the page.
- Non-goals: real stock or restock tracking, an events calendar, user accounts or sign-up, saved locations,
  news search or archives.
- Anti-goals: an empty or broken section when a source is down; storing passwords; showing a visitor's location to
  anyone else; copying articles (headline, source, date and link only).

## Approaches (user picked 1)

1. **Daily fetch saved to DynamoDB (chosen).** A scheduled Lambda (like the price refresh) pulls the news feeds and
   the Boston shop list and stores them. The page reads only the saved copy. Fast, and survives a source outage.
2. Fetch on page load with a one-hour cache. No job, but a source hiccup shows an empty section.
3. Fetch in the visitor's browser. Most sources block cross-origin requests, so it's unreliable.

## Design

### Sources (checked 2026-12-01)

- News: the Google News RSS search `pokemon tcg` (US English) and the PokemonBlog.com RSS feed both return 200.
  PokeBeach blocks automated readers (403); Serebii, PokeGuardian and Reddit have no usable feed.
- Shops: OpenStreetMap through the public Overpass API. Query `shop` in `games|collector|toys|comics` within 10 km.
  The service can be busy (it returned "at capacity" once during the check), so handle failure.
- Requests send a generic User-Agent (`PokeManagerDemo/1.0`) and no personal details.

### Daily job: `refresh_front_page`

- `src/pokemanager/frontpage/feeds.py`: parse RSS 2.0 (stdlib `xml.etree`, `defusedxml` if it's already a
  dependency, otherwise stdlib with external entities off) into `{title, url, source, published}`.
  - Drop duplicate titles, keep the newest 12 by date, and strip HTML from titles.
  - For Google News items, `source` comes from the item's `<source>` tag.
- Drops: from the news items, pick those whose title matches
  `release|releases|prerelease|pre-release|restock|launch|coming|preorder|pre-order|drop`, newest 6. They show as
  "Coming soon" with headline and date. No separate source.
- `frontpage/shops.py`: `shops_near(lat, lon, radius_m=10000, client)` gives up to 8 shops sorted by distance,
  each `{name, lat, lon, distance_km, address, osm_url}`. Skip unnamed places.
- The job stores rows in a new `frontpage` table (pk `kind`: `news`, `drops`, `shops#boston`), each with `items`
  and `fetched_at`.
- **A source that fails or returns nothing leaves its previous row untouched.** One source failing doesn't stop the
  others.
- First data: the job runs once at deploy (or the seed script runs it), so the page isn't empty on day one.
- Schedule: EventBridge Scheduler, daily at 06:15 UTC, `retry_attempts=0`, in the Pipeline stack next to the price
  refresh. Timeout 2 minutes.

### Front page (`landing.html`), signed-out and signed-in alike

- **Graphics:** a hero strip of 6–8 card images, the highest-priced cards in the catalog that have an image (from
  `prices` and `catalog`; TCGdex scans already used on the site). Cache in-process for 10 minutes.
  - On narrow screens it scrolls sideways inside its own box; the page itself never scrolls sideways.
- **News:** a list of headlines, each with its source and "3 days ago" timing, linking out
  (`target=_blank rel=noopener`). Show "Updated <date>".
- **Drops:** a "Coming soon" list, plus "Card shops near Boston" with each shop's name, distance and a map link.
  - **Use my location** button: asks the browser for its location. If allowed, it calls `GET /nearby?lat=&lon=`;
    the server rounds the coordinates to 2 decimals (about 1 km), calls Overpass with a 6-second timeout, and
    returns the shop list as an HTML fragment (htmx).
  - On a refusal, timeout or error, the Boston list stays, with a short note.
  - The coordinates are not stored or logged. Rate-limit `/nearby` per IP, in-process, 10 per minute.
- **Empty state:** if a row was never fetched, the section shows a calm "News is on its way" message, never a
  traceback.
- The existing hero copy and the three feature panels stay below the new sections.

### Header sign-in dropdown

- Signed out, the header's "Sign in" becomes a button that opens a small panel: email, password, a Sign in button,
  and a "Use the Cognito sign-in page" link to `/login` as the fallback.
  - It's built on `<details>`, so it works without JavaScript; Esc and outside-click close it.
- `POST /auth/password`, form-encoded, with the same-origin check used by the action routes:
  - The server calls Cognito `InitiateAuth` with `USER_PASSWORD_AUTH` (public client, no secret). It verifies the
    returned ID token's signature, issuer and audience via JWKS, then builds the session exactly as the hosted-UI
    callback does: same session row fields, cookie flags and role from the ID token's `role` claim.
  - Factor out one shared `_start_session(request, tokens, claims)`.
- **Errors:** wrong password or unknown user gives the same message, "Email or password is incorrect", returned
  as an htmx fragment inside the panel. A Cognito challenge (for example `NEW_PASSWORD_REQUIRED`) shows "Finish
  sign-in on the Cognito page" with the `/login` link. Throttling shows "Too many attempts, wait a minute".
- Never log the password or the tokens. The password is never stored.
- On success, the response sends `HX-Redirect` to the page the visitor was on (same-origin path only), defaulting
  to `/`.
- **Infra:** add `user_password=True` to the web client's `auth_flows`, and keep `admin_user_password`.
- `/login` (hosted UI) and `/auth/callback` stay unchanged; `current_user` still redirects to `/login`.

### Infra summary

- A `frontpage` table in the Data stack: on-demand, pk `kind`.
  - Web gets read access.
  - The refresh Lambda gets read and write access.
- The `RefreshFrontPage` Lambda in Pipeline uses the existing image and a new handler.
- The Cognito client adds the `user_password` auth flow.

## Constraints

- Python 3.12, FastAPI, Jinja, htmx 1.9.12. No new front-end libraries. httpx for fetching.
- The tests make no network calls: feeds, Overpass and Cognito are faked; RSS fixtures live in `tests/fixtures`.
- No new secrets. The user's email and the demo password never appear in code or logs.

## Left to the builder

The exact layout and CSS (matching `base.html`'s existing tokens), the RSS edge cases, the Overpass query details,
and the relative-time formatting.

## Settled after the builder check (my calls)

- **Role claim:** `role` is a top-level ID-token claim added by the pre-token-generation trigger
  (`src/pokemanager/identity/pre_token.py`). The trigger runs for `USER_PASSWORD_AUTH` too, so the password flow
  reads it the same way.
- **Rate-limit key:** the web service runs one task (`desired_count=1`), so in-process state is fine.
  - The key is the last address in `X-Forwarded-For`, the one the ALB appended (the CloudFront edge). That is
    coarse but adequate for a demo; the limit only protects Overpass.
  - Raise it to 30 per minute so visitors who share an edge don't block each other.
- **First data:** a runbook step after deploy invokes the `RefreshFrontPage` Lambda, and `scripts/seed.py --demo`
  calls the same refresh. There's no custom resource, so a busy Overpass can't fail a deploy.
- **Redirect:** `_start_session(request, tokens, claims, next_path="/")`. The callback keeps `/`; the password
  route passes the validated `next` path.
- **Feed URLs:**
  - `https://news.google.com/rss/search?q=pokemon+tcg&hl=en-US&gl=US&ceid=US:en`
  - `https://pokemonblog.com/feed/`

  Both are RSS 2.0, confirmed on 2026-12-02.
