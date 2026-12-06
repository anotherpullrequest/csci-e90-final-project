"""Grading-guide Knowledge Base: S3 Vectors store, Titan embeddings, the bundled guide as the S3 data source.

The Grade Lambda and the Grading tools retrieve from it (bedrock:Retrieve). Ingestion starts on every deploy where
the guide text changed, so the index follows the file in src/pokemanager/grading/grading_guide.md.
"""
import hashlib
from pathlib import Path

import aws_cdk as cdk
from aws_cdk import aws_bedrock as bedrock
from aws_cdk import aws_iam as iam
from aws_cdk import aws_s3 as s3
from aws_cdk import aws_s3_deployment as s3deploy
from aws_cdk import aws_s3vectors as s3vectors
from aws_cdk import custom_resources as cr
from constructs import Construct

GUIDE_DIR = Path(__file__).resolve().parents[2] / "src" / "pokemanager" / "grading"
GUIDE_FILE = "grading_guide.md"
EMBEDDING_MODEL = "amazon.titan-embed-text-v2:0"
DIMENSIONS = 1024
CHUNK_TOKENS, CHUNK_OVERLAP_PCT = 300, 20


class KnowledgeStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        docs = s3.Bucket(self, "Docs", block_public_access=s3.BlockPublicAccess.BLOCK_ALL, enforce_ssl=True,
                         encryption=s3.BucketEncryption.S3_MANAGED, removal_policy=cdk.RemovalPolicy.DESTROY,
                         auto_delete_objects=True)
        deployment = s3deploy.BucketDeployment(
            self, "Guide", destination_bucket=docs, destination_key_prefix="grading/",
            sources=[s3deploy.Source.asset(str(GUIDE_DIR), exclude=["*", f"!{GUIDE_FILE}"])])

        vector_bucket = s3vectors.CfnVectorBucket(self, "Vectors")
        index = s3vectors.CfnIndex(
            self, "Index", vector_bucket_arn=vector_bucket.attr_vector_bucket_arn, index_name="grading-guide",
            data_type="float32", dimension=DIMENSIONS, distance_metric="cosine",
            metadata_configuration=s3vectors.CfnIndex.MetadataConfigurationProperty(
                non_filterable_metadata_keys=["AMAZON_BEDROCK_TEXT"]))

        embedding_arn = f"arn:aws:bedrock:{self.region}::foundation-model/{EMBEDDING_MODEL}"
        role = iam.Role(self, "KbRole", assumed_by=iam.ServicePrincipal("bedrock.amazonaws.com", conditions={
            "StringEquals": {"aws:SourceAccount": self.account},
            "ArnLike": {"aws:SourceArn": f"arn:aws:bedrock:{self.region}:{self.account}:knowledge-base/*"}}))
        policy = iam.Policy(self, "KbPolicy", statements=[
            iam.PolicyStatement(actions=["bedrock:InvokeModel"], resources=[embedding_arn]),
            iam.PolicyStatement(actions=["s3:GetObject", "s3:ListBucket"],
                                resources=[docs.bucket_arn, docs.arn_for_objects("grading/*")],
                                conditions={"StringEquals": {"aws:ResourceAccount": self.account}}),
            iam.PolicyStatement(actions=["s3vectors:PutVectors", "s3vectors:GetVectors", "s3vectors:DeleteVectors",
                                         "s3vectors:QueryVectors", "s3vectors:GetIndex"],
                                resources=[index.attr_index_arn]),
        ])
        policy.attach_to_role(role)

        kb = bedrock.CfnKnowledgeBase(
            self, "GradingGuide", name="pokemanager-grading-guide", role_arn=role.role_arn,
            description="PSA and CGC grading standards used by the Grade step and the assistant",
            knowledge_base_configuration=bedrock.CfnKnowledgeBase.KnowledgeBaseConfigurationProperty(
                type="VECTOR",
                vector_knowledge_base_configuration=bedrock.CfnKnowledgeBase.VectorKnowledgeBaseConfigurationProperty(
                    embedding_model_arn=embedding_arn,
                    embedding_model_configuration=bedrock.CfnKnowledgeBase.EmbeddingModelConfigurationProperty(
                        bedrock_embedding_model_configuration=bedrock.CfnKnowledgeBase.BedrockEmbeddingModelConfigurationProperty(
                            dimensions=DIMENSIONS, embedding_data_type="FLOAT32")))),
            storage_configuration=bedrock.CfnKnowledgeBase.StorageConfigurationProperty(
                type="S3_VECTORS",
                s3_vectors_configuration=bedrock.CfnKnowledgeBase.S3VectorsConfigurationProperty(
                    index_arn=index.attr_index_arn)))
        kb.node.add_dependency(policy)

        source = bedrock.CfnDataSource(
            self, "GuideSource", knowledge_base_id=kb.attr_knowledge_base_id, name="grading-guide",
            data_deletion_policy="RETAIN",  # the vector index is destroyed with the stack anyway
            data_source_configuration=bedrock.CfnDataSource.DataSourceConfigurationProperty(
                type="S3", s3_configuration=bedrock.CfnDataSource.S3DataSourceConfigurationProperty(
                    bucket_arn=docs.bucket_arn, inclusion_prefixes=["grading/"])),
            vector_ingestion_configuration=bedrock.CfnDataSource.VectorIngestionConfigurationProperty(
                chunking_configuration=bedrock.CfnDataSource.ChunkingConfigurationProperty(
                    chunking_strategy="FIXED_SIZE",
                    fixed_size_chunking_configuration=bedrock.CfnDataSource.FixedSizeChunkingConfigurationProperty(
                        max_tokens=CHUNK_TOKENS, overlap_percentage=CHUNK_OVERLAP_PCT))))

        # Re-ingest whenever the guide text changes: the physical id carries the file hash.
        guide_hash = hashlib.sha256((GUIDE_DIR / GUIDE_FILE).read_bytes()).hexdigest()[:16]
        ingest_call = cr.AwsSdkCall(
            service="bedrock-agent", action="StartIngestionJob",
            parameters={"knowledgeBaseId": kb.attr_knowledge_base_id, "dataSourceId": source.attr_data_source_id},
            physical_resource_id=cr.PhysicalResourceId.of(f"ingest-{guide_hash}"))
        ingest = cr.AwsCustomResource(
            self, "Ingest", on_create=ingest_call, on_update=ingest_call, install_latest_aws_sdk=False,
            policy=cr.AwsCustomResourcePolicy.from_statements([
                iam.PolicyStatement(actions=["bedrock:StartIngestionJob"], resources=[kb.attr_knowledge_base_arn])]))
        ingest.node.add_dependency(deployment)
        ingest.node.add_dependency(source)

        self.kb_id = kb.attr_knowledge_base_id
        cdk.CfnOutput(self, "KnowledgeBaseId", value=self.kb_id)
        cdk.CfnOutput(self, "DataSourceId", value=source.attr_data_source_id)
