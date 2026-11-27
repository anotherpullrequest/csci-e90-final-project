import aws_cdk as cdk
from aws_cdk import aws_dynamodb as ddb
from aws_cdk import aws_s3 as s3
from constructs import Construct

from pokemanager.repos.tables import TABLE_SPECS


class DataStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)
        self.tables: dict[str, ddb.Table] = {}
        for name, (pk, sk, gsis, ttl) in TABLE_SPECS.items():
            table = ddb.Table(
                self, f"{name.title()}Table",
                partition_key=ddb.Attribute(name=pk, type=ddb.AttributeType.STRING),
                sort_key=ddb.Attribute(name=sk, type=ddb.AttributeType.STRING) if sk else None,
                billing_mode=ddb.BillingMode.PAY_PER_REQUEST, time_to_live_attribute=ttl,
                removal_policy=cdk.RemovalPolicy.DESTROY)
            for index, attr in gsis.items():
                table.add_global_secondary_index(index_name=index,
                                                 partition_key=ddb.Attribute(name=attr, type=ddb.AttributeType.STRING))
            self.tables[name] = table
            cdk.CfnOutput(self, f"Table{name.title()}", value=table.table_name)
        self.photos_bucket = s3.Bucket(
            self, "Photos", event_bridge_enabled=True, block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True, encryption=s3.BucketEncryption.S3_MANAGED,
            cors=[s3.CorsRule(allowed_methods=[s3.HttpMethods.POST, s3.HttpMethods.GET],
                              allowed_origins=self.cors_origins(), allowed_headers=["*"], max_age=3000)],
            removal_policy=cdk.RemovalPolicy.DESTROY, auto_delete_objects=True)
        cdk.CfnOutput(self, "PhotosBucket", value=self.photos_bucket.bucket_name)

    def cors_origins(self) -> list[str]:
        return ["*"]  # tightened in Task 14
