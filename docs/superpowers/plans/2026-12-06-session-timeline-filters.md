# Session Timeline Filters Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The admin session timeline can be filtered by verdict (plus "Needs approval") and rule, and the approvals page opens a session already filtered to its open approvals.

**Architecture:** `GET /admin/activity/{sub}/{session_id}` gains `decision` and `rule` query params applied after `decorate()`; `decision=needs-approval` keeps approvable denies without an override. The filter form sits outside `#activity` so the 5 s refresh (which already carries the query through `refresh_url`) never swaps it. The approvals page links with `?decision=needs-approval`.

**Tech Stack:** FastAPI + Jinja + htmx.

**Spec:** decided in chat on 2026-12-06: verdict dropdown matching the feed's (allow, deny, confirm, error, approved, declined) plus "Needs approval"; a rule dropdown; "All calls" clears; approvals "Review" links open the filtered view; Why panels keep working.

## Global Constraints

- Filter values: `decision` ∈ `VERDICTS` ∪ {`needs-approval`}, `rule` ∈ `RULE_NAMES`; anything else means no filter.
- The anchor `#call-<sk>` from the approvals page must still land on the call (the call is in the filtered set by construction).

## Review Focus

- A session with no call matching the filter shows "No calls match" with an "All calls" link, not the empty-session text (Task 1 test).
- `needs-approval` excludes a deny already answered by an `admin_override` (Task 1 test).
- A rule filter matches `rules_matched` as well as `rule_id` (Task 1 test).
- The partial refresh keeps the query (existing `refresh_url` behaviour; Task 1 asserts `hx-get` carries `decision=`).
- Approve/decline forms still render inside the filtered view (Task 1 test).

---

### Task 1: Filtered session route and page

**Files:**
- Modify: `src/pokemanager/web/routes_admin.py` (`session()`), `src/pokemanager/web/templates/admin_session.html`, `src/pokemanager/web/templates/admin_approvals.html`
- Test: `tests/web/test_admin.py`, `tests/web/test_admin_actions.py`

**Interfaces:**
- Produces: `session(..., decision: str = "", rule: str = "")`; template context gains `f={"decision", "rule"}`, `rules=RULE_NAMES`, `filtered: bool`.

- [ ] Write `test_session_filters_by_verdict_rule_and_needs_approval`, `test_session_filter_form_and_refresh_keep_the_query`, `test_approvals_link_opens_the_filtered_session`; run, see them fail.
- [ ] Implement; run `pytest tests/web/test_admin.py tests/web/test_admin_actions.py -q`; full suite; deploy `PokeManagerWeb`; verify in the local moto harness with the browser.
