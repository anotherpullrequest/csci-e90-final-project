from pokemanager.identity.pre_token import handler


def event(groups):
    return {"triggerSource": "TokenGeneration_HostedAuth", "request": {"groupConfiguration": {"groupsToOverride": groups}},
            "response": {}}


def role_of(out):
    return out["response"]["claimsOverrideDetails"]["claimsToAddOrOverride"]["role"]


def test_pre_token_role_admin():
    assert role_of(handler(event(["collector", "admin"]), None)) == "admin"


def test_pre_token_role_default_collector():
    assert role_of(handler(event(["collector"]), None)) == "collector"
    assert role_of(handler({"request": {}, "response": {}}, None)) == "collector"
