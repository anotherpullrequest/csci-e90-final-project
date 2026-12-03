# Marketplace page: short design

Status: draft for approval, 2026-12-02.

## Intent

Collectors can only buy through the assistant today. A Marketplace page lets them browse what other collectors are
selling and buy with a click. The purchase still goes through the Gateway and Cedar, so the policy is visible without
the chat: clicking the overpriced or unverified demo listing shows a live denial.

## Approaches (user picked A)

- **A (chosen): a Marketplace page over the existing community listings.** Buy uses the existing Gateway
  `buy_listing` tool with the user's token (`source="button"`), exactly like the Confirm and grade buttons.
- B: a PokeManager Shop with a cart and checkout. **Deferred.** When it's built, checkout is a plain store purchase,
  not Cedar-governed (user's call), and Shop orders feed the return cases.

## Design

- **Nav:** a collector sees a **Marketplace** tab. The admin doesn't.
- **`GET /marketplace`**, signed in, collectors:
  - Shows the active listings as a card grid: image, name, set, listing price, market price with a "x% vs market"
    hint, condition, seller with a "verified" badge, and the description (escaped, collapsed when long).
  - Search box (name, set or listing id) and a set filter. Sorted by price, cheapest first.
  - Listings the user is selling ("You") show "Your listing" and no Buy button.
  - Shows the user's budget left this month.
- **Buy:** `POST /listings/{listing_id}/buy`, with the same-origin check.
  - Calls `buy_listing` through the Gateway with the user's token.
  - Shows the result in place, reusing `outcome_html`:
    - "Bought L-… for $X";
    - "Not allowed: <rule>";
    - over $100, the **Confirm** button the chat uses (a pending confirmation is created by the interceptor);
    - an error message.
  - A note is added to the chat session, as the Confirm button does, so the assistant knows.
  - The call appears in the admin feed with source "button".
- **Missing cards:** on the collection page with "Show missing" on, a missing card that has active listings shows
  "For sale from $X" linking to `/marketplace?q=<card name>`.
- **Empty state:** "Nothing for sale right now."

## Non-goals

Selling from this page (listing stays in the assistant), choosing quantities, seller pages, the Shop.

## Left to the builder

The layout and CSS (matching the site), how long a description is before it collapses, and the image size.
