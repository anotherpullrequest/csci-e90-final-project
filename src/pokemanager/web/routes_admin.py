"""Admin → Agent Activity: users → sessions → session detail, read from the decisions table."""
import time
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse

from pokemanager.gateway.rules import RULE_NAMES, kebab
from pokemanager.models import User
from pokemanager.web.auth import require_admin

router = APIRouter(prefix="/admin/activity")
SINCE = {"1h": 3600, "24h": 86400, "all": None}
TRACE_URL = ("https://console.aws.amazon.com/cloudwatch/home?region={region}"
             "#gen-ai-observability/agent-core?traceId={trace}")
_EMAILS: dict = {"at": 0, "map": {}}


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


@router.get("", response_class=HTMLResponse)
def users(request: Request, decision: str = "", rule: str = "", since: str = "all",
          user: User = Depends(require_admin), emails: dict = Depends(user_emails)):
    repo = request.app.state.deps.repos.decisions
    rows = repo.all_rows()
    cutoff = SINCE.get(since)
    if cutoff:
        rows = [r for r in rows if int(r["ts"]) >= time.time() - cutoff]
    if decision in ("allow", "deny", "error"):
        rows = [r for r in rows if r.get("decision") == decision]
    if rule in RULE_NAMES:
        rows = [r for r in rows if r.get("rule_id") == rule or rule in (r.get("rules_matched") or [])]
    return _render(request, "admin_users.html", {
        "user": user, "users": repo.users(rows), "emails": emails, "rules": RULE_NAMES,
        "f": {"decision": decision, "rule": rule, "since": since if since in SINCE else "all"}})


@router.get("/{sub}", response_class=HTMLResponse)
def sessions(sub: str, request: Request, user: User = Depends(require_admin), emails: dict = Depends(user_emails)):
    return _render(request, "admin_sessions.html", {
        "user": user, "sub": sub, "email": emails.get(sub, sub),
        "sessions": request.app.state.deps.repos.decisions.sessions(sub)})


@router.get("/{sub}/{session_id}", response_class=HTMLResponse)
def session(sub: str, session_id: str, request: Request, user: User = Depends(require_admin),
            emails: dict = Depends(user_emails)):
    rows = request.app.state.deps.repos.decisions.session(sub, session_id)
    region = request.app.state.settings.region
    calls = []
    for r in rows:
        facts, inputs = r.get("trusted_facts") or {}, r.get("agent_inputs") or {}
        keys = sorted(set(facts) | set(inputs))
        calls.append({**r, "keys": [(k, inputs.get(k, ""), facts.get(k, ""),
                                     k in inputs and k in facts and inputs[k] != facts[k]) for k in keys],
                      "also": [m for m in (r.get("rules_matched") or []) if m != r.get("rule_id")],
                      "trace_url": TRACE_URL.format(region=region, trace=r["trace_id"]) if r.get("trace_id") else None,
                      "time": time.strftime("%H:%M:%S", time.gmtime(int(r["ts"])))})
    return _render(request, "admin_session.html", {"user": user, "sub": sub, "email": emails.get(sub, sub),
                                                   "session_id": session_id, "calls": calls})


def filter_url(f: dict, **change) -> str:
    return "?" + urlencode({k: v for k, v in {**f, **change}.items() if v})
