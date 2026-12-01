"""AgentCore: Gateway (4 Lambda targets, one interceptor for both phases, Cedar policy engine) and the Runtime agent.

Depends on Web (for the Cognito app client). Web reads the Gateway URL and Runtime ARN from SSM at start-up, so
there is no stack cycle.
"""
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_bedrockagentcore as ac
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_ssm as ssm
from aws_cdk.aws_ecr_assets import Platform
from constructs import Construct

from infra.stacks.assets import ASSET_EXCLUDES
from pokemanager.gateway.facts import TRUSTED
from pokemanager.gateway.rules import TOOLS, cedar_policies

ROOT = str(Path(__file__).resolve().parents[2])
SSM_PREFIX = "/pokemanager"
SESSION_HEADER = "X-Amzn-Bedrock-AgentCore-Runtime-Custom-X-Pm-Session"
T = ac.SchemaDefinitionType

# What the agent is asked to send. Trusted facts are added to each schema by _with_facts.
TOOL_SPECS = {
    "get_inventory": ("List the user's cards with values and the collection total.",
                      {"query": (T.STRING, "Filter by card name"), "set_id": (T.STRING, "Filter by set id")}, []),
    "get_prices": ("Current prices (cents) for up to 25 catalog card ids.",
                   {"card_ids": (T.ARRAY, "Catalog card ids")}, ["card_ids"]),
    "list_for_sale": ("List one of the user's cards on the Community marketplace.",
                      {"item_id": (T.STRING, "Inventory item id"), "ask_cents": (T.INTEGER, "Asking price in cents")},
                      ["item_id", "ask_cents"]),
    "search_marketplace": ("Search active Community marketplace listings.",
                           {"query": (T.STRING, "Card name or set")}, []),
    "buy_listing": ("Buy a Community marketplace listing (final sale).",
                    {"listing_id": (T.STRING, "Listing id")}, ["listing_id"]),
    "get_grading": ("Read the stored grading check for one of the user's cards.",
                    {"item_id": (T.STRING, "Inventory item id")}, ["item_id"]),
    "search_grading_guide": ("Search the PSA/CGC grading guide.", {"query": (T.STRING, "Question")}, ["query"]),
    "submit_grading": ("Submit one of the user's cards for grading.",
                       {"item_id": (T.STRING, "Inventory item id")}, ["item_id"]),
    "get_orders": ("List the user's PokeManager Shop orders.", {}, []),
    "return_order": ("Return an item from a PokeManager Shop order.",
                     {"order_id": (T.STRING, "Order id"), "item_id": (T.STRING, "Order item id"),
                      "reason": (T.STRING, "changed_mind | shipping_damage | unexpected_damage | wrong_item | defective")},
                     ["order_id", "item_id", "reason"]),
}


# Cedar only evaluates schema-declared arguments, so the trusted facts are declared too. The interceptor replaces any
# value the agent sends for them.
SET_BY_SYSTEM = "Set by PokeManager; any value you send is replaced. Leave it out."
FACT_TYPES = {"user_sub": T.STRING, "user_role": T.STRING, "card_owner": T.STRING, "order_owner": T.STRING,
              "seller_verified": T.BOOLEAN, "user_confirmed": T.BOOLEAN, "is_graded": T.BOOLEAN,
              "is_opened": T.BOOLEAN, "has_grading_check": T.BOOLEAN}


def _with_facts(tool: str, props: dict) -> dict:
    facts = {f: (FACT_TYPES.get(f, T.INTEGER), SET_BY_SYSTEM)
             for f in ("user_sub", "user_role", *TRUSTED.get(tool, ()))}
    return {**props, **facts}


def _schema(props: dict, required: list) -> ac.SchemaDefinition:
    built = {}
    for name, (typ, desc) in props.items():
        kw = {"items": ac.SchemaDefinition(type=T.STRING)} if typ == T.ARRAY else {}
        built[name] = ac.SchemaDefinition(type=typ, description=desc, **kw)
    return ac.SchemaDefinition(type=T.OBJECT, properties=built, required=required or None)


class AgentStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, *, user_pool, user_pool_client, tables: dict, model_id: str,
                 kb_id: str | None = None, **kwargs):
        super().__init__(scope, id, **kwargs)
        discovery = (f"https://cognito-idp.{self.region}.amazonaws.com/{user_pool.user_pool_id}"
                     "/.well-known/openid-configuration")
        env = {"REGION": self.region, "COGNITO_USER_POOL_ID": user_pool.user_pool_id,
               "COGNITO_CLIENT_ID": user_pool_client.user_pool_client_id,
               **{f"TABLE_{n.upper()}": t.table_name for n, t in tables.items()}}
        if kb_id:
            env["KB_ID"] = kb_id

        def fn(name: str, handler: str, memory: int = 512) -> lambda_.DockerImageFunction:
            f = lambda_.DockerImageFunction(
                self, name, architecture=lambda_.Architecture.ARM_64, memory_size=memory,
                timeout=cdk.Duration.seconds(30), environment=env,
                code=lambda_.DockerImageCode.from_image_asset(
                    ROOT, file="docker/lambda.Dockerfile", cmd=[handler], platform=Platform.LINUX_ARM64,
                    exclude=ASSET_EXCLUDES))
            for t in tables.values():
                t.grant_read_write_data(f)
            return f

        interceptor = fn("Interceptor", "pokemanager.gateway.interceptor.handler")
        engine = ac.PolicyEngine(self, "PolicyEngine", policy_engine_name="pokemanager_policies")
        gateway = ac.Gateway(
            self, "Gateway", gateway_name="pokemanager-gateway",
            authorizer_configuration=ac.GatewayAuthorizer.using_custom_jwt(
                discovery_url=discovery, allowed_clients=[user_pool_client.user_pool_client_id]),
            interceptor_configurations=[ac.LambdaInterceptor.for_request(interceptor, pass_request_headers=True),
                                        ac.LambdaInterceptor.for_response(interceptor, pass_request_headers=True)],
            policy_engine_configuration=ac.GatewayPolicyEngineConfig(policy_engine=engine,
                                                                     mode=ac.PolicyEngineMode.ENFORCE))
        gateway.role.add_to_principal_policy(iam.PolicyStatement(
            actions=["bedrock-agentcore:PartiallyAuthorizeActions", "bedrock-agentcore:AuthorizeAction",
                     "bedrock-agentcore:GetPolicyEngine"],
            resources=[f"arn:aws:bedrock-agentcore:{self.region}:{self.account}:policy-engine/*",
                       f"arn:aws:bedrock-agentcore:{self.region}:{self.account}:gateway/*"]))
        interceptor.grant_invoke(gateway.role)

        for target in sorted(set(TOOLS.values())):
            handler = f"pokemanager.gateway.tools.{target.lower()}_handler"
            f = fn(f"{target}Tools", handler)
            if kb_id and target == "Grading":
                f.add_to_role_policy(iam.PolicyStatement(
                    actions=["bedrock:Retrieve"],
                    resources=[f"arn:aws:bedrock:{self.region}:{self.account}:knowledge-base/{kb_id}"]))
            defs = [ac.ToolDefinition(name=tool, description=TOOL_SPECS[tool][0],
                                      input_schema=_schema(_with_facts(tool, TOOL_SPECS[tool][1]), TOOL_SPECS[tool][2]))
                    for tool, tgt in TOOLS.items() if tgt == target]
            gateway.add_lambda_target(f"{target}Target", gateway_target_name=target, lambda_function=f,
                                      tool_schema=ac.ToolSchema.from_inline(defs))

        # One Policy per rule, named after the rule: the deny message names the policy, the admin page shows it.
        for name, statement in cedar_policies(gateway.gateway_arn).items():
            p = ac.Policy(self, f"Policy_{name}", policy_engine=engine, policy_name=name,
                          statement=ac.PolicyStatement.from_cedar(statement),
                          validation_mode=ac.PolicyValidationMode.FAIL_ON_ANY_FINDINGS)
            p.node.add_dependency(gateway)

        runtime = ac.Runtime(
            self, "Assistant", runtime_name="pokemanager_assistant",
            agent_runtime_artifact=ac.AgentRuntimeArtifact.from_asset(
                ROOT, file="agent/Dockerfile", platform=Platform.LINUX_ARM64, exclude=ASSET_EXCLUDES),
            authorizer_configuration=ac.RuntimeAuthorizerConfiguration.using_jwt(
                discovery, allowed_clients=[user_pool_client.user_pool_client_id]),
            request_header_configuration=ac.RequestHeaderConfiguration(
                allowlisted_headers=["Authorization", SESSION_HEADER]),
            environment_variables={"GATEWAY_URL": gateway.gateway_url, "BEDROCK_MODEL_ID": model_id},
            tracing_enabled=True)
        runtime.role.add_to_principal_policy(iam.PolicyStatement(
            actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream", "bedrock:Converse",
                     "bedrock:ConverseStream"],
            resources=["arn:aws:bedrock:*::foundation-model/*",
                       f"arn:aws:bedrock:*:{self.account}:inference-profile/*"]))

        ssm.StringParameter(self, "GatewayUrlParam", parameter_name=f"{SSM_PREFIX}/gateway_url",
                            string_value=gateway.gateway_url)
        ssm.StringParameter(self, "RuntimeArnParam", parameter_name=f"{SSM_PREFIX}/runtime_arn",
                            string_value=runtime.agent_runtime_arn)
        cdk.CfnOutput(self, "GatewayUrl", value=gateway.gateway_url)
        cdk.CfnOutput(self, "RuntimeArn", value=runtime.agent_runtime_arn)
