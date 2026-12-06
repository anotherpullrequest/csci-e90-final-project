from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_events as events
from aws_cdk import aws_events_targets as targets
from aws_cdk import aws_iam as iam
from aws_cdk import aws_lambda as lambda_
from aws_cdk import aws_scheduler as scheduler
from aws_cdk import aws_scheduler_targets as scheduler_targets
from aws_cdk import aws_stepfunctions as sfn
from aws_cdk import aws_stepfunctions_tasks as tasks
from aws_cdk.aws_ecr_assets import Platform
from constructs import Construct

from infra.stacks.assets import ASSET_EXCLUDES

ROOT = str(Path(__file__).resolve().parents[2])
HANDLERS = "pokemanager.pipeline.handlers"
UNUSED = "unused-by-pipeline"


class PipelineStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, *, tables: dict, photos_bucket, model_id: str,
                 kb_id: str | None = None, **kwargs):
        super().__init__(scope, id, **kwargs)
        env = {
            "REGION": self.region, "BEDROCK_MODEL_ID": model_id, "PHOTOS_BUCKET": photos_bucket.bucket_name,
            **{f"TABLE_{name.upper()}": t.table_name for name, t in tables.items()},
            # Web-only settings, required by Settings but never used in the pipeline.
            "COGNITO_DOMAIN": UNUSED, "COGNITO_CLIENT_ID": UNUSED, "COGNITO_USER_POOL_ID": UNUSED,
            "BASE_URL": UNUSED, "SESSION_SECRET": UNUSED,
        }
        if kb_id:
            env["KB_ID"] = kb_id

        def image(handler: str) -> lambda_.DockerImageCode:
            return lambda_.DockerImageCode.from_image_asset(
                ROOT, file="docker/lambda.Dockerfile", cmd=[f"{HANDLERS}.{handler}"], platform=Platform.LINUX_ARM64,
                exclude=ASSET_EXCLUDES)

        def fn(name: str, handler: str) -> lambda_.DockerImageFunction:
            f = lambda_.DockerImageFunction(
                self, name, code=image(handler),
                architecture=lambda_.Architecture.ARM_64, memory_size=1024, timeout=cdk.Duration.seconds(120),
                environment=env)
            for name in ("catalog", "prices"):
                tables[name].grant_read_data(f)
            for name in ("uploads", "grading"):
                tables[name].grant_read_write_data(f)
            photos_bucket.grant_read(f)
            f.add_to_role_policy(iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:Converse"],
                resources=[f"arn:aws:bedrock:*::foundation-model/*",
                           f"arn:aws:bedrock:*:{self.account}:inference-profile/*"]))
            if kb_id:
                f.add_to_role_policy(iam.PolicyStatement(
                    actions=["bedrock:Retrieve"],
                    resources=[f"arn:aws:bedrock:{self.region}:{self.account}:knowledge-base/{kb_id}"]))
            return f

        identify, grade, fail = fn("Identify", "identify_handler"), fn("Grade", "grade_handler"), fn("MarkFailedFn", "fail_handler")
        mark_failed = tasks.LambdaInvoke(self, "MarkFailed", lambda_function=fail, payload_response_only=True) \
            .next(sfn.Fail(self, "Failed"))
        identify_task = tasks.LambdaInvoke(self, "IdentifyCard", lambda_function=identify, payload_response_only=True,
                                           retry_on_service_exceptions=True)
        grade_task = tasks.LambdaInvoke(self, "GradeCard", lambda_function=grade, payload_response_only=True,
                                        retry_on_service_exceptions=True)
        for t in (identify_task, grade_task):
            t.add_catch(mark_failed, errors=["States.ALL"], result_path="$.error")
        self.state_machine = sfn.StateMachine(
            self, "PhotoPipeline",
            definition_body=sfn.DefinitionBody.from_chainable(identify_task.next(grade_task)),
            timeout=cdk.Duration.minutes(5))
        events.Rule(self, "ManifestUploaded", event_pattern=events.EventPattern(
            source=["aws.s3"], detail_type=["Object Created"],
            detail={"bucket": {"name": [photos_bucket.bucket_name]}, "object": {"key": [{"suffix": "manifest.json"}]}}),
            targets=[targets.SfnStateMachine(self.state_machine)])

        # Daily market-price refresh: TCGdex -> price_history + prices.raw_cents. Only the three price tables.
        refresh = lambda_.DockerImageFunction(
            self, "RefreshPrices", code=image("refresh_prices_handler"),
            architecture=lambda_.Architecture.ARM_64, memory_size=512, timeout=cdk.Duration.minutes(10),
            environment=env, retry_attempts=0)  # Scheduler invokes async; a failed day must not re-run 3x
        tables["catalog"].grant_read_write_data(refresh)  # set_rarity
        tables["prices"].grant_read_write_data(refresh)
        tables["price_history"].grant_read_write_data(refresh)
        scheduler.Schedule(self, "DailyPriceRefresh",
                           schedule=scheduler.ScheduleExpression.cron(minute="0", hour="6"),
                           target=scheduler_targets.LambdaInvoke(refresh),
                           description="Record TCGplayer market prices daily")
        self.refresh_function = refresh

        # Daily front-page content: news feeds and Boston card shops -> the frontpage table only.
        front = lambda_.DockerImageFunction(
            self, "RefreshFrontPage", code=image("refresh_front_page_handler"),
            architecture=lambda_.Architecture.ARM_64, memory_size=512, timeout=cdk.Duration.minutes(2),
            environment=env, retry_attempts=0)
        tables["frontpage"].grant_read_write_data(front)
        scheduler.Schedule(self, "DailyFrontPageRefresh",
                           schedule=scheduler.ScheduleExpression.cron(minute="15", hour="6"),
                           target=scheduler_targets.LambdaInvoke(front),
                           description="Refresh front-page news and nearby shops daily")
        cdk.CfnOutput(self, "RefreshFrontPageName", value=front.function_name)
