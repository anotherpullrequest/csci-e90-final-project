"""Admin console: live decision feed, sessions and session timeline, read from the decisions table."""
import time
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from pokemanager.gateway.risk import mismatches, risk, verdict
from pokemanager.gateway.rules import RULE_NAMES, RULE_TEXT, kebab
from pokemanager.models import User
from pokemanager.web.auth import require_admin

router = APIRouter(prefix="/admin")
SINCE = {"1h": 3600, "24h": 86400, "all": None}
FEED_SIZE = 50
VERDICTS = ("allow", "deny", "confirm", "error", "approved", "declined")
NEEDS_APPROVAL = "needs-approval"  # session filter: approvable denies an admin hasn't answered yet
TRACE_URL = ("https://console.aws.amazon.com/cloudwatch/home?region={region}"
             "#gen-ai-observability/agent-core?traceId={trace}")
_EMAILS: dict = {"at": 0, "map": {}}


def trace_root(header: str) -> str:
    """The X-Ray trace id out of an X-Amzn-Trace-Id header ("Self=…;Root=1-…;Parent=…;Sampled=1" or "Root=1-…")."""
    for part in header.split(";"):
        k, _, v = part.strip().partition("=")
        if k == "Root" and v:
            return v
    return header


def user_emails(request: Request) -> dict:
    """sub → email from Cognito, cached 60 s. Emails are joined here, never stored in decision rows."""
    if time.time() - _EMAILS["at"] > 60:
        import boto3
        s = request.app.state.settings
        client = boto3.client("cognito-idp", region_name=s.region)
        out = {}
        for page in client.get_paginator("list_users").paginate(UserPoolId=s.cognito_user_pool_id):
            for u in page["Users"]:
                attrs = {a["Name"]: a["Value"] for a in u.get("Attributes", [])}
                if "sub" in attrs:
                    out[attrs["sub"]] = attrs.get("email", u["Username"])
        _EMAILS.update(at=time.time(), map=out)
    return _EMAILS["map"]


def _render(request: Request, name: str, ctx: dict) -> HTMLResponse:
    ctx = {**ctx, "partial": request.headers.get("HX-Request") == "true", "kebab": kebab,
           "refresh_url": str(request.url.path) + (f"?{request.url.query}" if request.url.query else "")}
    return request.app.state.templates.TemplateResponse(request, name, ctx)


def overrides_by_target(rows: list[dict]) -> dict[str, dict]:
    """Deny row sk -> the admin_override row that answered it."""
    return {r["overrides"]: r for r in rows if r.get("tool") == "admin_override" and r.get("overrides")}


def pending_count(deps) -> int:
    from pokemanager.web.routes_admin_actions import pending_returns
    return len(pending_returns(deps.repos, deps.repos.decisions.all_rows()))


def decorate(r: dict, overrides: dict, region: str) -> dict:
    """A decision row plus what the console shows: verdict, risk, the sent/trusted table and the rule text."""
    facts, raw, inputs = r.get("trusted_facts") or {}, r.get("raw_inputs") or {}, r.get("agent_inputs") or {}
    sent = {**inputs, **raw}
    keys = sorted(set(facts) | set(sent))
    level, reasons = risk(r)
    bad = set(mismatches(r)) | {k for k in inputs if k in facts and inputs[k] != facts[k]}
    return {**r, "verdict": verdict(r), "risk": level, "reasons": reasons,
            "keys": [(k, sent.get(k, ""), facts.get(k, ""), k in bad) for k in keys],
            "rule_text": RULE_TEXT.get(r.get("rule_id") or "", ""),
            "also": [m for m in (r.get("rules_matched") or []) if m != r.get("rule_id")],
            "override": overrides.get(r.get("sk", "")),
            "trace_id": trace_root(r["trace_id"]) if r.get("trace_id") else None,
            "trace_url": TRACE_URL.format(region=region, trace=trace_root(r["trace_id"])) if r.get("trace_id") else None,
            "time": time.strftime("%H:%M:%S", time.gmtime(int(r["ts"])))}


@router.get("", response_class=HTMLResponse)
def feed(request: Request, decision: str = "", rule: str = "", risk_: str = Query("", alias="risk"),
         since: str = "all", user_: str = Query("", alias="user"), seen: int = 0,
         user: User = Depends(require_admin), emails: dict = Depends(user_emails)):
    deps = request.app.state.deps
    all_rows = deps.repos.decisions.all_rows()
    overrides = overrides_by_target(all_rows)
    now = time.time()
    rows = all_rows
    cutoff = SINCE.get(since)
    if cutoff:
        rows = [r for r in rows if int(r["ts"]) >= now - cutoff]
    if user_:
        rows = [r for r in rows if r["user_sub"] == user_]
    if rule in RULE_NAMES:
        rows = [r for r in rows if r.get("rule_id") == rule or rule in (r.get("rules_matched") or [])]
    region = request.app.state.settings.region
    calls = [decorate(r, overrides, region) for r in sorted(rows, key=lambda r: (r["ts"], r["sk"]), reverse=True)]
    if decision in VERDICTS:
        calls = [c for c in calls if c["verdict"] == decision]
    if risk_ in ("low", "medium", "high"):
        calls = [c for c in calls if c["risk"] == risk_]
    day = [r for r in all_rows if int(r["ts"]) >= now - 86400]
    denies = sum(1 for r in day if r.get("decision") == "deny")
    tiles = {"calls_24h": len(day), "deny_rate": round(100 * denies / len(day)) if day else 0,
             "high": sum(1 for c in calls if c["risk"] == "high"), "pending": pending_count(deps)}
    newest = max((int(c["ts"]) for c in calls), default=seen)
    query = {k: v for k, v in {"decision": decision, "rule": rule, "risk": risk_, "since": since,
                               "user": user_}.items() if v and not (k == "since" and v == "all")}
    return _render(request, "admin_feed.html", {
        "user": user, "calls": calls[:FEED_SIZE], "emails": emails, "rules": RULE_NAMES, "tiles": tiles,
        "seen": seen, "poll_url": "/admin?" + urlencode({**query, "seen": newest}),
        "users": sorted({r["user_sub"] for r in all_rows}),
        "f": {"decision": decision, "rule": rule, "risk": risk_, "since": since if since in SINCE else "all",
              "user": user_}})


@router.get("/activity")
def old_activity(request: Request, user: User = Depends(require_admin)):
    q = request.url.query
    return RedirectResponse("/admin" + (f"?{q}" if q else ""), status_code=303)


@router.get("/activity/{sub}", response_class=HTMLResponse)
def sessions(sub: str, request: Request, user: User = Depends(require_admin), emails: dict = Depends(user_emails)):
    return _render(request, "admin_sessions.html", {
        "user": user, "sub": sub, "email": emails.get(sub, sub),
        "sessions": request.app.state.deps.repos.decisions.sessions(sub)})


@router.get("/activity/{sub}/{session_id}", response_class=HTMLResponse)
def session(sub: str, session_id: str, request: Request, decision: str = "", rule: str = "",
            user: User = Depends(require_admin), emails: dict = Depends(user_emails)):
    """One session's calls. `decision` is a verdict or `needs-approval` (approvable denies not yet answered);
    `rule` matches the deciding rule or any matched rule. Unknown values mean no filter."""
    repo = request.app.state.deps.repos.decisions
    rows = repo.session(sub, session_id)
    overrides = overrides_by_target(rows)
    region = request.app.state.settings.region
    from pokemanager.web.routes_admin_actions import approvable
    calls = [{**decorate(r, overrides, region), "approvable": approvable(r)} for r in rows]
    decision = decision if decision in VERDICTS or decision == NEEDS_APPROVAL else ""
    rule = rule if rule in RULE_NAMES else ""
    if decision == NEEDS_APPROVAL:
        calls = [c for c in calls if c["approvable"] and not c["override"]]
    elif decision:
        calls = [c for c in calls if c["verdict"] == decision]
    if rule:
        calls = [c for c in calls if c.get("rule_id") == rule or rule in (c.get("rules_matched") or [])]
    return _render(request, "admin_session.html", {
        "user": user, "sub": sub, "email": emails.get(sub, sub), "session_id": session_id, "calls": calls,
        "verdicts": VERDICTS, "rules": RULE_NAMES, "f": {"decision": decision, "rule": rule},
        "filtered": bool(decision or rule)})
