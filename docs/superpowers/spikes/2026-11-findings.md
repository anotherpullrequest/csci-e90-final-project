# Spike findings — November 2026

Plan 2 is built from these findings. Account: personal course account. Region: us-east-1. Run on 2026-11-27.

## AgentCore (Task 1)

What I built with boto3 (`spikes/agentcore/`, everything tagged `project=pokemanager-spike`):
- **Gateway:** MCP protocol with a Cognito `CUSTOM_JWT` authorizer (`allowedClients` = the app client).
- **Target:** one Lambda target `Shop` with tool `buy_listing(listing_id, price_cents)`, using credential provider `GATEWAY_IAM_ROLE`.
- **Interceptors:** one Lambda configured twice:
  - as the **REQUEST** interceptor, with `passRequestHeaders: true`;
  - as the **RESPONSE** interceptor.
- **Policy engine:** attached in `ENFORCE` mode, with two policies:
  - `permit_all`: `permit(principal, action, resource == AgentCore::Gateway::"<arn>")`;
  - `over_limit`: `forbid` when `context.input.price_cents > 10000`.
- **Runtime:** a minimal agent on AgentCore Runtime (code zip on S3, `PYTHON_3_12`), with JWT inbound auth and `requestHeaderAllowlist: ["Authorization"]`.

### Q1: Does Cedar see the interceptor's overwrite?

**Answer: yes.** Cedar evaluates the arguments *after* the request interceptor rewrites them.

Evidence:
- The agent sent `price_cents: 5` and the interceptor overwrote it to 99999. The call was **denied**:
  `{"error":{"code":-32002,"message":"Tool Execution Denied: Tool call not allowed due to policy enforcement [Policy evaluation denied due to over_limit-9mw2ftlhuk]"}}`
- The agent sent `price_cents: 99999` for listing `OK-7` and the interceptor lowered it to 50. The call was **allowed**, and the tool received `{"listing_id":"OK-7","injected_sub":"84d8…","price_cents":50}`.
- The interceptor can also **add** arguments that aren't in the tool's input schema (`injected_sub`). Cedar still evaluated the request, and the extra argument reached the Lambda.

**Consequence:** approach B stands as designed. The request interceptor loads trusted facts and writes them into `params.arguments`. Cedar decides on them through `context.input.*`.

### Q2: Where does the deny reason surface?

**Answer: in the JSON-RPC error message, which names the policy by its name plus an id suffix. The `@id` annotation is not used. The response interceptor runs on denied calls. Policy writes no decision logs.**

Evidence:
- **Response body:** `Policy evaluation denied due to over_limit-9mw2ftlhuk`. That is `<policy name>-<policy id>`. The `@id("over-limit")` annotation does not appear.
- **Response interceptor:** it runs on the denied call and receives:
  `gatewayResponse = {"statusCode":200,"body":{"jsonrpc":"2.0","id":1,"error":{"code":-32002,"message":"Tool Execution Denied: …over_limit-9mw2ftlhuk]"}}, "headers":{}, "path":"/mcp", "httpMethod":"POST", "isStreamingResponse":false}`
  - The HTTP status is 200 with a JSON-RPC error.
  - `requestContext` was `null` in both interceptors.
- **Decision logs:** AWS docs (*AgentCore generated gateway observability data*) say: "Gateway application logs don't include policy authorization decisions." Only Policy CloudWatch metrics exist, plus trace spans when Gateway tracing is enabled.

**Consequences for Plan 2:**
- **Name the Policy resources after the rule** (`over_budget`, `confirm_large_purchase`, …). Parse the rule name from the message with the regex `denied due to ([a-z0-9_]+)-[a-z0-9]+\]`.
- **Record decisions in the response interceptor:** it writes a decisions-table row (rule, allow/deny, the trusted facts, session id) for both allowed and denied calls. The Admin page reads that table. Plan 2 is the source of record for decisions; the CloudWatch spans are only an add-on.
- **Response interceptor output:** return only `{"statusCode", "body"}` in `transformedGatewayResponse`. Passing the whole `gatewayResponse` back (with `path`, `headers` and so on) gives `InterceptorException - Received invalid response from interceptor`.

### Q3: Can Runtime forward the user's JWT to the Gateway?

**Answer: yes, through the header allowlist.** I didn't need the AgentCore Identity token exchange.

Evidence:
- The agent saw request headers `["Authorization", "baggage", "workloadaccesstoken"]`.
- The agent called the Gateway with the inbound `Authorization` header.
- The interceptor decoded the end user's `sub` (`84d8…`, `token_use: access`) and injected it. The allow and deny calls through Runtime behaved the same as direct calls.

**Consequences for Plan 2:**
- Runtime uses JWT inbound auth (same Cognito pool and client as the web app) and `requestHeaderAllowlist: ["Authorization"]`.
- FastAPI invokes Runtime with the user's **access token**, and the agent's Gateway MCP client reuses that header.
- The interceptor takes `sub` from the token, never from the agent's arguments.
- One thing to watch: `workloadaccesstoken` is also present, so Identity is available if we need it later.

### Q4: CDK coverage

**Answer: full coverage.** I checked `aws-cdk-lib` **2.278.0**. The stable module `aws_cdk.aws_bedrockagentcore` has:
- **L2 constructs:** `Gateway`, `GatewayTarget`, `LambdaInterceptor`, `PolicyEngine`, `Policy`, `Runtime`, `RuntimeEndpoint` and `Memory`.
  - The `Gateway` L2 takes `interceptor_configurations`, `policy_engine_configuration` and `exception_level`, and has `add_lambda_target` and `add_interceptor`.
- **L1 constructs:** `CfnGateway`, `CfnGatewayTarget`, `CfnPolicyEngine`, `CfnPolicy`, `CfnRuntime`, `CfnMemory`, and others.

**Consequence:** Plan 2 builds all AgentCore pieces in CDK. No custom resources or boto3 scripts are needed.

The Gateway execution role needs `bedrock-agentcore:PartiallyAuthorizeActions`, `AuthorizeAction` and `GetPolicyEngine` on `policy-engine/*` and `gateway/*` (from the *Policy IAM permissions* doc), plus `lambda:InvokeFunction` on the target and interceptor functions.

### Q5: Does the response interceptor see `tools/list`?

**Answer: yes.** It receives the full `result.tools` list (names prefixed with `<Target>___`), and it can return a filtered `body`.

**Consequence:** optional tool filtering per role is possible in Plan 2 or 3.

### Other notes
- **Tool names:** the Cedar action is `AgentCore::Action::"<TargetName>___<tool>"`, and the resource is `AgentCore::Gateway::"<gateway arn>"`.
- **Lambda tool context:** the target Lambda's `context.client_context.custom` holds the gateway id, target id, tool name and MCP message id, but **no user identity**. User identity must come in through the interceptor's injected argument.
- **Validation mode:** I created the policies with `validationMode=IGNORE_ALL_FINDINGS`. Plan 2 should try `FAIL_ON_ANY_FINDINGS` to get schema checking.
- **Spike cost:** about $0, within free tier and pennies.

## Vision (Task 2)

See below.
