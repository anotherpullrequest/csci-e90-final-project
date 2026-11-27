from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_cognito as cognito
from aws_cdk import aws_lambda as lambda_
from constructs import Construct

SRC = str(Path(__file__).resolve().parents[2] / "src")


class IdentityStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)
        pre_token = lambda_.Function(
            self, "PreToken", runtime=lambda_.Runtime.PYTHON_3_12, architecture=lambda_.Architecture.ARM_64,
            handler="pokemanager.identity.pre_token.handler",
            code=lambda_.Code.from_asset(SRC, exclude=["**/__pycache__", "*.egg-info"]),
            timeout=cdk.Duration.seconds(5))
        self.user_pool = cognito.UserPool(
            self, "Users", user_pool_name="pokemanager", self_sign_up_enabled=False,
            sign_in_aliases=cognito.SignInAliases(email=True), auto_verify=cognito.AutoVerifiedAttrs(email=True),
            password_policy=cognito.PasswordPolicy(min_length=12),
            account_recovery=cognito.AccountRecovery.NONE,
            lambda_triggers=cognito.UserPoolTriggers(pre_token_generation=pre_token),
            removal_policy=cdk.RemovalPolicy.DESTROY)
        for name in ("collector", "admin"):
            cognito.CfnUserPoolGroup(self, f"Group{name.title()}", user_pool_id=self.user_pool.user_pool_id, group_name=name)
        cdk.CfnOutput(self, "UserPoolId", value=self.user_pool.user_pool_id)
