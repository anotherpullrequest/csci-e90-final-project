import json

import pytest
from aws_cdk.assertions import Match


@pytest.fixture(scope="module")
def t(templates):
    return templates.web


def test_alb_ingress_only_from_cloudfront_prefix_list(t):
    t.has_resource_properties("AWS::EC2::SecurityGroupIngress", Match.object_like(
        {"SourcePrefixListId": Match.any_value(), "FromPort": 80, "ToPort": 80}))
    sgs = t.find_resources("AWS::EC2::SecurityGroup")
    alb_sg = next(v for k, v in sgs.items() if "LB" in k)
    assert not any(r.get("CidrIp") == "0.0.0.0/0" for r in alb_sg["Properties"].get("SecurityGroupIngress", []))
    standalone = t.find_resources("AWS::EC2::SecurityGroupIngress")
    assert not any(r["Properties"].get("CidrIp") == "0.0.0.0/0" for r in standalone.values())


def test_vpc_has_no_nat(t):
    t.resource_count_is("AWS::EC2::NatGateway", 0)


def test_user_pool_client_has_no_secret_and_callback(t):
    t.has_resource_properties("AWS::Cognito::UserPoolClient", {
        "GenerateSecret": False, "AllowedOAuthFlows": ["code"],
        "AllowedOAuthScopes": Match.array_with(["openid", "email", "profile"]),
        "CallbackURLs": [{"Fn::Join": ["", ["https://", Match.any_value(), "/auth/callback"]]}]})


def test_cognito_domain_prefix(t):
    t.has_resource_properties("AWS::Cognito::UserPoolDomain", {"Domain": "pokemanager-123456789012"})


def test_distribution_disables_caching(t):
    dist = next(iter(t.find_resources("AWS::CloudFront::Distribution").values()))["Properties"]["DistributionConfig"]
    behavior = dist["DefaultCacheBehavior"]
    assert behavior["CachePolicyId"] == "4135ea2d-6df8-44a3-9df3-4b5a84be39ad"  # Managed-CachingDisabled
    assert behavior["ViewerProtocolPolicy"] == "redirect-to-https"
    assert len(behavior["AllowedMethods"]) == 7
    assert dist["Origins"][0]["CustomOriginConfig"]["OriginProtocolPolicy"] == "http-only"


def test_container_env_and_secret(t):
    td = next(iter(t.find_resources("AWS::ECS::TaskDefinition").values()))["Properties"]
    assert td["Cpu"] == "512" and td["Memory"] == "1024"
    c = td["ContainerDefinitions"][0]
    names = {e["Name"] for e in c["Environment"]}
    for required in ("REGION", "BEDROCK_MODEL_ID", "PHOTOS_BUCKET", "TABLE_SESSIONS", "COGNITO_DOMAIN",
                     "COGNITO_CLIENT_ID", "COGNITO_USER_POOL_ID", "BASE_URL"):
        assert required in names
    assert [s["Name"] for s in c["Secrets"]] == ["SESSION_SECRET"]
    assert "SESSION_SECRET" not in names
    assert c["PortMappings"][0]["ContainerPort"] == 8000


def test_health_check_path(t):
    t.has_resource_properties("AWS::ElasticLoadBalancingV2::TargetGroup", {"HealthCheckPath": "/healthz"})


def test_bucket_cors_limited_to_site(t):
    cors = next(iter(t.find_resources("Custom::AWS").values()))["Properties"]["Create"]
    text = json.dumps(cors)
    assert "putBucketCors" in text and "AllowedOrigins" in text and "https://" in text
    assert 'AllowedOrigins\\":[\\"*' not in text


def test_site_url_output(t):
    t.has_output("SiteUrl", {})


def test_web_client_allows_user_password(t):
    t.has_resource_properties("AWS::Cognito::UserPoolClient", {
        "ExplicitAuthFlows": Match.array_with(["ALLOW_USER_PASSWORD_AUTH", "ALLOW_ADMIN_USER_PASSWORD_AUTH"])})
