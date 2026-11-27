"""Delete everything setup.py / runtime.py created. Safe to re-run."""
import json, time
from pathlib import Path
import boto3
STATE = Path(__file__).parent / "state.json"
S = json.loads(STATE.read_text()) if STATE.exists() else {}
R = "us-east-1"
ctl = boto3.client("bedrock-agentcore-control", region_name=R)
def quiet(f, *a, **k):
    try: return f(*a, **k)
    except Exception as e: print("skip:", f.__name__, type(e).__name__)
if "runtime_id" in S:
    quiet(ctl.delete_agent_runtime, agentRuntimeId=S["runtime_id"])
for pid in S.get("policies", {}).values():
    quiet(ctl.delete_policy, policyEngineId=S["engine_id"], policyId=pid)
if "target_id" in S:
    quiet(ctl.delete_gateway_target, gatewayIdentifier=S["gateway_id"], targetId=S["target_id"])
    time.sleep(10)
if "gateway_id" in S:
    quiet(ctl.delete_gateway, gatewayIdentifier=S["gateway_id"])
if "engine_id" in S:
    for _ in range(30):
        try: ctl.delete_policy_engine(policyEngineId=S["engine_id"]); break
        except ctl.exceptions.ResourceNotFoundException: break
        except Exception as e: print("retry engine:", type(e).__name__); time.sleep(10)
lam = boto3.client("lambda", region_name=R); logs = boto3.client("logs", region_name=R)
for name in S.get("functions", {}):
    quiet(lam.delete_function, FunctionName=name)
    quiet(logs.delete_log_group, logGroupName=f"/aws/lambda/{name}")
for g in logs.describe_log_groups(logGroupNamePrefix="/aws/bedrock-agentcore/runtimes/pm_spike_agent")["logGroups"]:
    quiet(logs.delete_log_group, logGroupName=g["logGroupName"])
iam = boto3.client("iam")
for name in S.get("roles", {}):
    quiet(iam.delete_role_policy, RoleName=name, PolicyName="inline"); quiet(iam.delete_role, RoleName=name)
if "pool_id" in S:
    quiet(boto3.client("cognito-idp", region_name=R).delete_user_pool, UserPoolId=S["pool_id"])
if "bucket" in S:
    b = boto3.resource("s3").Bucket(S["bucket"]); quiet(lambda: b.objects.all().delete()); quiet(b.delete)
for w in ctl.list_workload_identities()["workloadIdentities"]:
    if w["name"].startswith("pm_spike_agent"):
        quiet(ctl.delete_workload_identity, name=w["name"])
STATE.unlink(missing_ok=True); print("teardown done")
