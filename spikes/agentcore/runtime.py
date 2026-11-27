"""Spike Q3: deploy the minimal agent to Runtime with JWT inbound auth, then invoke it with the user's token."""
import json, time, urllib.parse, urllib.request, uuid, sys
import boto3
from setup import state, save, role, REGION, TAG, acct
from call import token
s3 = boto3.client("s3", region_name=REGION)
ctl = boto3.client("bedrock-agentcore-control", region_name=REGION)
bucket = f"pm-spike-{acct}"
if "bucket" not in state:
    s3.create_bucket(Bucket=bucket)
    s3.put_bucket_tagging(Bucket=bucket, Tagging={"TagSet": [{"Key": "project", "Value": "pokemanager-spike"}]})
    state["bucket"] = bucket; save()
s3.upload_file("agent.zip", bucket, "agent/agent.zip")
pol = {"Version": "2012-10-17", "Statement": [
    {"Effect": "Allow", "Action": ["logs:*", "xray:*", "cloudwatch:PutMetricData"], "Resource": "*"},
    {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": f"arn:aws:s3:::{bucket}/*"}]}
rrole = role("pm-spike-runtime", "bedrock-agentcore.amazonaws.com", pol)
if "runtime_arn" not in state:
    time.sleep(10)
    r = ctl.create_agent_runtime(
        agentRuntimeName="pm_spike_agent", roleArn=rrole, networkConfiguration={"networkMode": "PUBLIC"},
        agentRuntimeArtifact={"codeConfiguration": {"code": {"s3": {"bucket": bucket, "prefix": "agent/agent.zip"}},
                                                    "runtime": "PYTHON_3_12", "entryPoint": ["main.py"]}},
        authorizerConfiguration={"customJWTAuthorizer": {
            "discoveryUrl": f"https://cognito-idp.{REGION}.amazonaws.com/{state['pool_id']}/.well-known/openid-configuration",
            "allowedClients": [state["client_id"]]}},
        requestHeaderConfiguration={"requestHeaderAllowlist": ["Authorization"]},
        environmentVariables={"GATEWAY_URL": state["gateway_url"]}, tags=TAG)
    state.update(runtime_arn=r["agentRuntimeArn"], runtime_id=r["agentRuntimeId"]); save()
while (st := ctl.get_agent_runtime(agentRuntimeId=state["runtime_id"]))["status"] != "READY":
    if "FAIL" in st["status"]: sys.exit(f"runtime {st['status']} {st.get('failureReason')}")
    time.sleep(5)
url = f"https://bedrock-agentcore.{REGION}.amazonaws.com/runtimes/{urllib.parse.quote(state['runtime_arn'], safe='')}/invocations?qualifier=DEFAULT"
req = urllib.request.Request(url, method="POST", data=json.dumps({"listing_id": sys.argv[1] if len(sys.argv) > 1 else "OK-9"}).encode(),
    headers={"Authorization": f"Bearer {token()}", "Content-Type": "application/json",
             "X-Amzn-Bedrock-AgentCore-Runtime-Session-Id": uuid.uuid4().hex + uuid.uuid4().hex[:8]})
try:
    with urllib.request.urlopen(req) as r: print(r.status, r.read().decode()[:3000])
except urllib.error.HTTPError as e: print(e.code, e.read().decode()[:3000])
