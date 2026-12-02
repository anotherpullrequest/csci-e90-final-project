from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_cloudfront as cf
from aws_cdk import aws_cloudfront_origins as origins
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_ec2 as ec2
from aws_cdk import aws_ecs as ecs
from aws_cdk import aws_ecs_patterns as patterns
from aws_cdk import aws_iam as iam
from aws_cdk import aws_secretsmanager as sm
from aws_cdk import custom_resources as cr
from aws_cdk.aws_ecr_assets import Platform
from constructs import Construct

from infra.stacks.assets import ASSET_EXCLUDES

ROOT = str(Path(__file__).resolve().parents[2])
CLOUDFRONT_PREFIX_LIST = "com.amazonaws.global.cloudfront.origin-facing"


class WebStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, *, user_pool: cognito.IUserPool, tables: dict, photos_bucket,
                 model_id: str, **kwargs):
        super().__init__(scope, id, **kwargs)
        vpc = ec2.Vpc(self, "Vpc", max_azs=2, nat_gateways=0,
                      subnet_configuration=[ec2.SubnetConfiguration(name="public", subnet_type=ec2.SubnetType.PUBLIC)])
        cluster = ecs.Cluster(self, "Cluster", vpc=vpc)
        session_secret = sm.Secret(self, "SessionSecret", description="PokeManager web session signing key",
                                   generate_secret_string=sm.SecretStringGenerator(password_length=48, exclude_punctuation=True),
                                   removal_policy=cdk.RemovalPolicy.DESTROY)
        svc = patterns.ApplicationLoadBalancedFargateService(
            self, "Service", cluster=cluster, cpu=512, memory_limit_mib=1024, desired_count=1,
            public_load_balancer=True, open_listener=False, assign_public_ip=True,
            task_subnets=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PUBLIC),
            runtime_platform=ecs.RuntimePlatform(cpu_architecture=ecs.CpuArchitecture.ARM64,
                                                 operating_system_family=ecs.OperatingSystemFamily.LINUX),
            task_image_options=patterns.ApplicationLoadBalancedTaskImageOptions(
                image=ecs.ContainerImage.from_asset(
                    ROOT, file="docker/web.Dockerfile", platform=Platform.LINUX_ARM64,
                    exclude=ASSET_EXCLUDES),
                container_port=8000,
                secrets={"SESSION_SECRET": ecs.Secret.from_secrets_manager(session_secret)}),
            circuit_breaker=ecs.DeploymentCircuitBreaker(rollback=True))
        prefix_list = ec2.PrefixList.from_lookup(self, "CloudFrontOrigins", prefix_list_name=CLOUDFRONT_PREFIX_LIST)
        svc.load_balancer.connections.allow_from(ec2.Peer.prefix_list(prefix_list.prefix_list_id), ec2.Port.tcp(80),
                                                 "CloudFront origin-facing only")
        svc.target_group.configure_health_check(path="/healthz", healthy_http_codes="200")

        dist = cf.Distribution(self, "Site", default_behavior=cf.BehaviorOptions(
            origin=origins.HttpOrigin(svc.load_balancer.load_balancer_dns_name,
                                      protocol_policy=cf.OriginProtocolPolicy.HTTP_ONLY),
            cache_policy=cf.CachePolicy.CACHING_DISABLED,
            origin_request_policy=cf.OriginRequestPolicy.ALL_VIEWER_EXCEPT_HOST_HEADER,
            allowed_methods=cf.AllowedMethods.ALLOW_ALL,
            viewer_protocol_policy=cf.ViewerProtocolPolicy.REDIRECT_TO_HTTPS))
        site = f"https://{dist.distribution_domain_name}"

        domain_prefix = f"pokemanager-{self.account}"
        cognito.UserPoolDomain(self, "Domain", user_pool=user_pool,
                               cognito_domain=cognito.CognitoDomainOptions(domain_prefix=domain_prefix))
        client = cognito.UserPoolClient(
            self, "WebClient", user_pool=user_pool, generate_secret=False,
            supported_identity_providers=[cognito.UserPoolClientIdentityProvider.COGNITO],
            o_auth=cognito.OAuthSettings(
                flows=cognito.OAuthFlows(authorization_code_grant=True),
                scopes=[cognito.OAuthScope.OPENID, cognito.OAuthScope.EMAIL, cognito.OAuthScope.PROFILE],
                callback_urls=[f"{site}/auth/callback"], logout_urls=[f"{site}/"]),
            auth_flows=cognito.AuthFlow(admin_user_password=True,  # scenario runner signs in demo users
                                        user_password=True),  # header sign-in dropdown
            prevent_user_existence_errors=True)
        self.user_pool_client = client

        container = svc.task_definition.default_container
        env = {
            "REGION": self.region, "BEDROCK_MODEL_ID": model_id, "PHOTOS_BUCKET": photos_bucket.bucket_name,
            **{f"TABLE_{name.upper()}": t.table_name for name, t in tables.items()},
            "COGNITO_DOMAIN": f"{domain_prefix}.auth.{self.region}.amazoncognito.com",
            "COGNITO_CLIENT_ID": client.user_pool_client_id, "COGNITO_USER_POOL_ID": user_pool.user_pool_id,
            "BASE_URL": site, "PM_SSM_PREFIX": "/pokemanager",  # Gateway URL + Runtime ARN, written by the Agent stack
        }
        for k, v in env.items():
            container.add_environment(k, v)
        role = svc.task_definition.task_role
        for t in tables.values():
            t.grant_read_write_data(role)
        photos_bucket.grant_read(role)
        photos_bucket.grant_put(role)
        role.add_to_principal_policy(iam.PolicyStatement(
            actions=["ssm:GetParameter"],
            resources=[f"arn:aws:ssm:{self.region}:{self.account}:parameter/pokemanager/*"]))
        role.add_to_principal_policy(iam.PolicyStatement(actions=["cognito-idp:ListUsers"],
                                                         resources=[user_pool.user_pool_arn]))

        cors = {"CORSRules": [{"AllowedMethods": ["POST", "GET"], "AllowedOrigins": [site],
                               "AllowedHeaders": ["*"], "MaxAgeSeconds": 3000}]}
        cr.AwsCustomResource(
            self, "PhotosCors",
            on_create=cr.AwsSdkCall(service="S3", action="putBucketCors",
                                    parameters={"Bucket": photos_bucket.bucket_name, "CORSConfiguration": cors},
                                    physical_resource_id=cr.PhysicalResourceId.of("photos-cors")),
            on_update=cr.AwsSdkCall(service="S3", action="putBucketCors",
                                    parameters={"Bucket": photos_bucket.bucket_name, "CORSConfiguration": cors},
                                    physical_resource_id=cr.PhysicalResourceId.of("photos-cors")),
            on_delete=cr.AwsSdkCall(service="S3", action="deleteBucketCors",
                                    parameters={"Bucket": photos_bucket.bucket_name}),
            policy=cr.AwsCustomResourcePolicy.from_sdk_calls(resources=[photos_bucket.bucket_arn]),
            install_latest_aws_sdk=False)
        cdk.CfnOutput(self, "SiteUrl", value=site)
