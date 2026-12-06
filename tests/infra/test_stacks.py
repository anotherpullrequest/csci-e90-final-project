import json

import aws_cdk as cdk
import pytest
from aws_cdk.assertions import Match


def test_pipeline_rule_matches_manifest_suffix(templates):
    templates.pipeline.has_resource_properties("AWS::Events::Rule", {"EventPattern": Match.object_like({
        "source": ["aws.s3"], "detail-type": ["Object Created"],
        "detail": Match.object_like({"object": {"key": [{"suffix": "manifest.json"}]}})})})


def test_state_machine_has_catch_to_markfailed(templates):
    sm = templates.pipeline.find_resources("AWS::StepFunctions::StateMachine")
    definition = json.dumps(next(iter(sm.values()))["Properties"]["DefinitionString"])
    assert "MarkFailed" in definition and "States.ALL" in definition and "Identify" in definition and "Grade" in definition


PHOTO_HANDLERS = ["pokemanager.pipeline.handlers.fail_handler", "pokemanager.pipeline.handlers.grade_handler",
                  "pokemanager.pipeline.handlers.identify_handler"]
REFRESH = "pokemanager.pipeline.handlers.refresh_prices_handler"


def _image_fns(templates):
    fns = templates.pipeline.find_resources("AWS::Lambda::Function", {"Properties": {"PackageType": "Image"}})
    return {f["Properties"]["ImageConfig"]["Command"][0]: (lid, f) for lid, f in fns.items()}


def test_three_pipeline_functions_with_handlers(templates):
    fns = _image_fns(templates)
    assert sorted(fns) == sorted(PHOTO_HANDLERS + [REFRESH, "pokemanager.pipeline.handlers.refresh_front_page_handler"])
    for cmd in PHOTO_HANDLERS:
        props = fns[cmd][1]["Properties"]
        assert props["MemorySize"] == 1024 and props["Timeout"] == 120


def test_refresh_function_sizing(templates):
    props = _image_fns(templates)[REFRESH][1]["Properties"]
    assert props["MemorySize"] == 512 and props["Timeout"] == 600


def test_refresh_is_not_retried_by_lambda(templates):
    lid = _image_fns(templates)[REFRESH][0]
    templates.pipeline.has_resource_properties("AWS::Lambda::EventInvokeConfig", {
        "FunctionName": {"Ref": lid}, "MaximumRetryAttempts": 0})


def test_daily_price_refresh_schedule(templates):
    lid = _image_fns(templates)[REFRESH][0]
    templates.pipeline.has_resource_properties("AWS::Scheduler::Schedule", {
        "ScheduleExpression": "cron(0 6 * * ? *)", "FlexibleTimeWindow": {"Mode": "OFF"},
        "Target": Match.object_like({"Arn": {"Fn::GetAtt": [lid, "Arn"]}})})


def test_refresh_iam_only_three_tables(templates):
    role = _image_fns(templates)[REFRESH][1]["Properties"]["Role"]["Fn::GetAtt"][0]
    policies = [p for p in templates.pipeline.find_resources("AWS::IAM::Policy").values()
                if {"Ref": role} in p["Properties"]["Roles"]]
    text = json.dumps(policies)
    assert policies and all(t in text for t in ("CatalogTable", "PricesTable", "PriceHistoryTable"))
    for forbidden in ("UploadsTable", "GradingTable", "InventoryTable", "SessionsTable", "bedrock", "Photos"):
        assert forbidden not in text


def test_web_role_can_read_price_history(templates):
    assert "PriceHistoryTable" in json.dumps(templates.web.find_resources("AWS::IAM::Policy"))


def test_pipeline_can_invoke_bedrock(templates):
    templates.pipeline.has_resource_properties("AWS::IAM::Policy", {"PolicyDocument": {"Statement": Match.array_with([
        Match.object_like({"Action": Match.array_with(["bedrock:InvokeModel"])})])}})


def test_tables_have_expected_keys(templates):
    templates.data.resource_count_is("AWS::DynamoDB::Table", 16)
    templates.data.has_resource_properties("AWS::DynamoDB::Table", {
        "KeySchema": [{"AttributeName": "user_sub", "KeyType": "HASH"}, {"AttributeName": "upload_id", "KeyType": "RANGE"}]})
    templates.data.has_resource_properties("AWS::DynamoDB::Table", {
        "GlobalSecondaryIndexes": [Match.object_like({"IndexName": "by_local_id"})]})
    templates.data.has_resource_properties("AWS::DynamoDB::Table", {
        "TimeToLiveSpecification": {"AttributeName": "expires_at", "Enabled": True}})


def test_bucket_is_private_and_sends_events(templates):
    templates.data.has_resource_properties("AWS::S3::Bucket", {
        "PublicAccessBlockConfiguration": {"BlockPublicAcls": True, "BlockPublicPolicy": True,
                                           "IgnorePublicAcls": True, "RestrictPublicBuckets": True}})
    templates.data.has_resource_properties("Custom::S3BucketNotifications", {
        "NotificationConfiguration": {"EventBridgeConfiguration": {}}})


def test_user_pool_groups_and_trigger(templates):
    templates.identity.has_resource_properties("AWS::Cognito::UserPool", {
        "AdminCreateUserConfig": {"AllowAdminCreateUserOnly": True},
        "LambdaConfig": Match.object_like({"PreTokenGeneration": Match.any_value()})})
    groups = templates.identity.find_resources("AWS::Cognito::UserPoolGroup")
    assert sorted(g["Properties"]["GroupName"] for g in groups.values()) == ["admin", "collector"]


def test_budget_is_50_usd(templates):
    templates.budget.has_resource_properties("AWS::Budgets::Budget", {"Budget": Match.object_like({
        "BudgetLimit": {"Amount": 50, "Unit": "USD"}, "TimeUnit": "MONTHLY"}),
        "NotificationsWithSubscribers": [Match.object_like({
            "Notification": Match.object_like({"Threshold": 80, "NotificationType": "ACTUAL"}),
            "Subscribers": [{"SubscriptionType": "EMAIL", "Address": "you@example.com"}]})]})


def test_missing_budget_email_fails_clearly():
    from infra.app import build
    with pytest.raises(ValueError, match="budget_email"):
        build(cdk.App())


def test_pipeline_cannot_touch_sessions_or_inventory(templates):
    policies = json.dumps(templates.pipeline.find_resources("AWS::IAM::Policy"))
    assert "SessionsTable" not in policies and "InventoryTable" not in policies
    assert "UploadsTable" in policies and "CatalogTable" in policies


def test_docker_assets_exclude_secrets():
    from pathlib import Path

    from infra.stacks.assets import ASSET_EXCLUDES
    assert {".env", ".env.*", "*.pem"} <= set(ASSET_EXCLUDES)
    ignore = Path(".dockerignore").read_text().split()
    assert ".env" in ignore and "*.pem" in ignore


FRONT = "pokemanager.pipeline.handlers.refresh_front_page_handler"


def test_front_page_refresh_function_and_schedule(templates):
    lid, fn = _image_fns(templates)[FRONT]
    assert fn["Properties"]["Timeout"] == 120 and fn["Properties"]["MemorySize"] == 512
    templates.pipeline.has_resource_properties("AWS::Scheduler::Schedule", {
        "ScheduleExpression": "cron(15 6 * * ? *)", "Target": Match.object_like({"Arn": {"Fn::GetAtt": [lid, "Arn"]}})})
    templates.pipeline.has_resource_properties("AWS::Lambda::EventInvokeConfig", {
        "FunctionName": {"Ref": lid}, "MaximumRetryAttempts": 0})
    templates.pipeline.has_output("RefreshFrontPageName", {})


def test_front_page_refresh_iam_only_frontpage_table(templates):
    role = _image_fns(templates)[FRONT][1]["Properties"]["Role"]["Fn::GetAtt"][0]
    text = json.dumps([p for p in templates.pipeline.find_resources("AWS::IAM::Policy").values()
                       if {"Ref": role} in p["Properties"]["Roles"]])
    assert "Frontpage" in text
    for forbidden in ("CatalogTable", "SessionsTable", "InventoryTable", "bedrock"):
        assert forbidden not in text


def test_refresh_can_write_rarity_to_the_catalog(templates):
    role = _image_fns(templates)[REFRESH][1]["Properties"]["Role"]["Fn::GetAtt"][0]
    policies = [p for p in templates.pipeline.find_resources("AWS::IAM::Policy").values()
                if {"Ref": role} in p["Properties"]["Roles"]]
    catalog = [st for p in policies for st in p["Properties"]["PolicyDocument"]["Statement"]
               if "CatalogTable" in json.dumps(st["Resource"])]
    assert any("dynamodb:UpdateItem" in st["Action"] for st in catalog)
