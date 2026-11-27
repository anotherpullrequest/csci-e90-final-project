"""Cognito pre-token-generation trigger: adds a `role` claim (admin if in the admin group, else collector)."""


def handler(event, ctx):
    groups = ((event.get("request") or {}).get("groupConfiguration") or {}).get("groupsToOverride") or []
    role = "admin" if "admin" in groups else "collector"
    event.setdefault("response", {})["claimsOverrideDetails"] = {"claimsToAddOrOverride": {"role": role}}
    return event
