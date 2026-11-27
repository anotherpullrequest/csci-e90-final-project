"""Throwaway spike: Gateway + interceptor + Policy engine. State goes to state.json (gitignored)."""
import io, json, secrets, time, zipfile
from pathlib import Path

import boto3

HERE = Path(__file__).parent
STATE = HERE / "state.json"
REGION = "us-east-1"
TAG = {"project": "pokemanager-spike"}
state = json.loads(STATE.read_text()) if STATE.exists() else {}


def save():
    STATE.write_text(json.dumps(state, indent=1))


iam = boto3.client("iam")
lam = boto3.client("lambda", region_name=REGION)
cog = boto3.client("cognito-idp", region_name=REGION)
ctl = boto3.client("bedrock-agentcore-control", region_name=REGION)
acct = boto3.client("sts").get_caller_identity()["Account"]


def role(name, service, policy):
    if name in state.get("roles", {}):
        return state["roles"][name]
    trust = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": service}, "Action": "sts:AssumeRole"}]}
    arn = iam.create_role(RoleName=name, AssumeRolePolicyDocument=json.dumps(trust),
                          Tags=[{"Key": "project", "Value": "pokemanager-spike"}])["Role"]["Arn"]
    iam.put_role_policy(RoleName=name, PolicyName="inline", PolicyDocument=json.dumps(policy))
    state.setdefault("roles", {})[name] = arn
    save()
    return arn


def zipped(path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.write(path, "index.py")
    return buf.getvalue()


def fn(name, src, role_arn):
    if name in state.get("functions", {}):
        return state["functions"][name]
    for _ in range(10):
        try:
            arn = lam.create_function(FunctionName=name, Runtime="python3.12", Role=role_arn, Handler="index.handler",
                                      Code={"ZipFile": zipped(src)}, Timeout=15, Tags=TAG)["FunctionArn"]
            break
        except lam.exceptions.InvalidParameterValueException:
            time.sleep(5)  # role propagation
    state.setdefault("functions", {})[name] = arn
    save()
    return arn


logs = {"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Action": ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"], "Resource": "*"}]}
lambda_role = role("pm-spike-lambda", "lambda.amazonaws.com", logs)
echo_arn = fn("pm-spike-echo", HERE / "lambdas/echo.py", lambda_role)
icpt_arn = fn("pm-spike-interceptor", HERE / "lambdas/interceptor.py", lambda_role)

# Cognito
if "pool_id" not in state:
    pool = cog.create_user_pool(PoolName="pm-spike", UserPoolTags=TAG,
                                Policies={"PasswordPolicy": {"MinimumLength": 12}})["UserPool"]
    state["pool_id"] = pool["Id"]
    client = cog.create_user_pool_client(UserPoolId=pool["Id"], ClientName="spike",
                                         ExplicitAuthFlows=["ALLOW_USER_PASSWORD_AUTH", "ALLOW_REFRESH_TOKEN_AUTH"])
    state["client_id"] = client["UserPoolClient"]["ClientId"]
    state["password"] = secrets.token_urlsafe(16) + "Aa1!"
    cog.admin_create_user(UserPoolId=pool["Id"], Username="spike-user", MessageAction="SUPPRESS")
    cog.admin_set_user_password(UserPoolId=pool["Id"], Username="spike-user", Password=state["password"], Permanent=True)
    save()

gw_policy = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Action": "lambda:InvokeFunction", "Resource": [echo_arn, icpt_arn]},
    {"Effect": "Allow", "Action": ["bedrock-agentcore:PartiallyAuthorizeActions", "bedrock-agentcore:AuthorizeAction", "bedrock-agentcore:GetPolicyEngine"],
     "Resource": [f"arn:aws:bedrock-agentcore:{REGION}:{acct}:policy-engine/*", f"arn:aws:bedrock-agentcore:{REGION}:{acct}:gateway/*"]}]}
gw_role = role("pm-spike-gateway", "bedrock-agentcore.amazonaws.com", gw_policy)

if "engine_id" not in state:
    e = ctl.create_policy_engine(name="pm_spike_engine", tags=TAG)
    state["engine_id"], state["engine_arn"] = e["policyEngineId"], e["policyEngineArn"]
    save()
while ctl.get_policy_engine(policyEngineId=state["engine_id"])["status"] != "ACTIVE":
    time.sleep(3)

if "gateway_id" not in state:
    time.sleep(10)
    g = ctl.create_gateway(
        name="pm-spike-gw", roleArn=gw_role, protocolType="MCP", authorizerType="CUSTOM_JWT",
        authorizerConfiguration={"customJWTAuthorizer": {
            "discoveryUrl": f"https://cognito-idp.{REGION}.amazonaws.com/{state['pool_id']}/.well-known/openid-configuration",
            "allowedClients": [state["client_id"]]}},
        interceptorConfigurations=[
            {"interceptor": {"lambda": {"arn": icpt_arn}}, "interceptionPoints": ["REQUEST"], "inputConfiguration": {"passRequestHeaders": True}},
            {"interceptor": {"lambda": {"arn": icpt_arn}}, "interceptionPoints": ["RESPONSE"], "inputConfiguration": {"passRequestHeaders": False}}],
        policyEngineConfiguration={"arn": state["engine_arn"], "mode": "ENFORCE"},
        exceptionLevel="DEBUG", tags=TAG)
    state.update(gateway_id=g["gatewayId"], gateway_arn=g["gatewayArn"], gateway_url=g["gatewayUrl"])
    save()
while (s := ctl.get_gateway(gatewayIdentifier=state["gateway_id"])["status"]) != "READY":
    if "FAIL" in s:
        raise SystemExit(f"gateway {s}: {ctl.get_gateway(gatewayIdentifier=state['gateway_id']).get('statusReasons')}")
    time.sleep(3)

if "target_id" not in state:
    t = ctl.create_gateway_target(
        gatewayIdentifier=state["gateway_id"], name="Shop",
        targetConfiguration={"mcp": {"lambda": {"lambdaArn": echo_arn, "toolSchema": {"inlinePayload": [{
            "name": "buy_listing", "description": "Buy a marketplace listing",
            "inputSchema": {"type": "object", "properties": {"listing_id": {"type": "string"}, "price_cents": {"type": "integer"}},
                            "required": ["listing_id", "price_cents"]}}]}}}},
        credentialProviderConfigurations=[{"credentialProviderType": "GATEWAY_IAM_ROLE"}])
    state["target_id"] = t["targetId"]
    save()
while (s := ctl.get_gateway_target(gatewayIdentifier=state["gateway_id"], targetId=state["target_id"])["status"]) != "READY":
    if "FAIL" in s:
        raise SystemExit(f"target {s}")
    time.sleep(3)

POLICIES = {
    "permit_all": f'permit(principal, action, resource == AgentCore::Gateway::"{state["gateway_arn"]}");',
    "over_limit": ('@id("over-limit")\n'
                   f'forbid(principal, action == AgentCore::Action::"Shop___buy_listing", resource == AgentCore::Gateway::"{state["gateway_arn"]}")\n'
                   'when { context.input.price_cents > 10000 };'),
}
for name, stmt in POLICIES.items():
    if name in state.get("policies", {}):
        continue
    p = ctl.create_policy(policyEngineId=state["engine_id"], name=name, definition={"cedar": {"statement": stmt}},
                          validationMode="IGNORE_ALL_FINDINGS")
    state.setdefault("policies", {})[name] = p["policyId"]
    save()
for name, pid in state["policies"].items():
    while (s := ctl.get_policy(policyEngineId=state["engine_id"], policyId=pid))["status"] not in ("ACTIVE",):
        if "FAIL" in s["status"]:
            raise SystemExit(f"policy {name} {s['status']}: {s.get('statusReasons')}")
        time.sleep(3)
print("ready:", state["gateway_url"])
