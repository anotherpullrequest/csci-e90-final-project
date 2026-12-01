from pokemanager.gateway.rules import RULE_NAMES

HANDLERS = "pokemanager.gateway.tools"


def test_four_targets(templates):
    targets = templates.agent.find_resources("AWS::BedrockAgentCore::GatewayTarget")
    names = sorted(t["Properties"]["Name"] for t in targets.values())
    assert names == ["Collection", "Grading", "Market", "Shop"]


def test_policies_named(templates):
    pols = templates.agent.find_resources("AWS::BedrockAgentCore::Policy")
    assert sorted(p["Properties"]["Name"] for p in pols.values()) == sorted(["collector_tools", *RULE_NAMES])
    assert {p["Properties"]["ValidationMode"] for p in pols.values()} == {"FAIL_ON_ANY_FINDINGS"}


def test_interceptor_both_phases(templates):
    [gw] = templates.agent.find_resources("AWS::BedrockAgentCore::Gateway").values()
    confs = gw["Properties"]["InterceptorConfigurations"]
    points = sorted(p for c in confs for p in c["InterceptionPoints"])
    assert points == ["REQUEST", "RESPONSE"]
    req = next(c for c in confs if "REQUEST" in c["InterceptionPoints"])
    assert all(c["InputConfiguration"]["PassRequestHeaders"] is True for c in confs)
    assert gw["Properties"]["PolicyEngineConfiguration"]["Mode"] == "ENFORCE"


def test_runtime_header_allowlist(templates):
    [rt] = templates.agent.find_resources("AWS::BedrockAgentCore::Runtime").values()
    headers = rt["Properties"]["RequestHeaderConfiguration"]["RequestHeaderAllowlist"]
    assert headers == ["Authorization", "X-Amzn-Bedrock-AgentCore-Runtime-Custom-X-Pm-Session"]
    assert "CustomJWTAuthorizer" in rt["Properties"]["AuthorizerConfiguration"]


def test_ssm_parameters_for_web(templates):
    params = templates.agent.find_resources("AWS::SSM::Parameter")
    assert sorted(p["Properties"]["Name"] for p in params.values()) == ["/pokemanager/gateway_url",
                                                                         "/pokemanager/runtime_arn"]


def test_web_reads_ssm_and_has_admin_flow(templates):
    import json
    web = json.dumps(templates.web.to_json())
    assert "PM_SSM_PREFIX" in web and "ssm:GetParameter" in web and "cognito-idp:ListUsers" in web
    assert "ALLOW_ADMIN_USER_PASSWORD_AUTH" in web


def test_trusted_fields_declared_in_tool_schemas(templates):
    """Cedar only sees schema-declared arguments, so every trusted fact must be in the tool's schema."""
    from pokemanager.gateway.facts import TRUSTED
    targets = templates.agent.find_resources("AWS::BedrockAgentCore::GatewayTarget")
    tools = {t["Name"]: t for tgt in targets.values()
             for t in tgt["Properties"]["TargetConfiguration"]["Mcp"]["Lambda"]["ToolSchema"]["InlinePayload"]}
    for tool, fields in TRUSTED.items():
        props = tools[tool]["InputSchema"]["Properties"]
        for f in (*fields, "user_sub", "user_role"):
            assert f in props, (tool, f)
    assert tools["buy_listing"]["InputSchema"]["Properties"]["seller_verified"]["Type"] == "boolean"
    assert "user_sub" in tools["get_inventory"]["InputSchema"]["Properties"]
