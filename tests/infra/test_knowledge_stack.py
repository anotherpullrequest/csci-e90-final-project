import json

from aws_cdk.assertions import Match

EMBED = "amazon.titan-embed-text-v2:0"


def test_vector_bucket_and_index(templates):
    templates.knowledge.resource_count_is("AWS::S3Vectors::VectorBucket", 1)
    templates.knowledge.has_resource_properties("AWS::S3Vectors::Index", {
        "DataType": "float32", "Dimension": 1024, "DistanceMetric": "cosine",
        "MetadataConfiguration": {"NonFilterableMetadataKeys": ["AMAZON_BEDROCK_TEXT"]}})


def test_knowledge_base_uses_s3_vectors_and_titan(templates):
    [kb] = templates.knowledge.find_resources("AWS::Bedrock::KnowledgeBase").values()
    props = kb["Properties"]
    assert props["StorageConfiguration"]["Type"] == "S3_VECTORS"
    assert "IndexArn" in props["StorageConfiguration"]["S3VectorsConfiguration"]
    vec = props["KnowledgeBaseConfiguration"]["VectorKnowledgeBaseConfiguration"]
    assert EMBED in json.dumps(vec["EmbeddingModelArn"])
    assert vec["EmbeddingModelConfiguration"]["BedrockEmbeddingModelConfiguration"]["Dimensions"] == 1024


def test_data_source_fixed_chunking(templates):
    templates.knowledge.has_resource_properties("AWS::Bedrock::DataSource", {
        "DataSourceConfiguration": Match.object_like({"Type": "S3"}),
        "VectorIngestionConfiguration": {"ChunkingConfiguration": {
            "ChunkingStrategy": "FIXED_SIZE",
            "FixedSizeChunkingConfiguration": {"MaxTokens": 300, "OverlapPercentage": 20}}}})


def test_service_role_trust_has_confused_deputy_guard(templates):
    roles = templates.knowledge.find_resources("AWS::IAM::Role", {"Properties": {
        "AssumeRolePolicyDocument": {"Statement": [Match.object_like({
            "Principal": {"Service": "bedrock.amazonaws.com"}})]}}})
    [role] = roles.values()
    cond = role["Properties"]["AssumeRolePolicyDocument"]["Statement"][0]["Condition"]
    assert "aws:SourceAccount" in json.dumps(cond["StringEquals"])
    assert "knowledge-base/*" in json.dumps(cond["ArnLike"])


def test_service_role_can_embed_read_docs_and_write_vectors(templates):
    text = json.dumps(templates.knowledge.find_resources("AWS::IAM::Policy"))
    assert EMBED in text and "s3:GetObject" in text and "s3:ListBucket" in text
    for action in ("s3vectors:PutVectors", "s3vectors:GetVectors", "s3vectors:DeleteVectors",
                   "s3vectors:QueryVectors", "s3vectors:GetIndex"):
        assert action in text


def test_guide_is_deployed_and_ingested(templates):
    templates.knowledge.resource_count_is("Custom::CDKBucketDeployment", 1)
    [ingest] = templates.knowledge.find_resources("Custom::AWS").values()
    for phase in ("Create", "Update"):
        call = json.dumps(ingest["Properties"][phase])
        assert "StartIngestionJob" in call and "knowledgeBaseId" in call and "dataSourceId" in call
    templates.knowledge.has_output("KnowledgeBaseId", {})


def test_docs_bucket_is_private(templates):
    templates.knowledge.has_resource_properties("AWS::S3::Bucket", {
        "PublicAccessBlockConfiguration": Match.object_like({"BlockPublicAcls": True, "RestrictPublicBuckets": True})})


def _image_fns(template):
    fns = template.find_resources("AWS::Lambda::Function", {"Properties": {"PackageType": "Image"}})
    return {f["Properties"]["ImageConfig"]["Command"][0]: f for f in fns.values()}


def test_grade_lambda_gets_kb_id_and_retrieve(templates):
    grade = _image_fns(templates.pipeline)["pokemanager.pipeline.handlers.grade_handler"]
    assert "KB_ID" in grade["Properties"]["Environment"]["Variables"]
    assert "bedrock:Retrieve" in json.dumps(templates.pipeline.find_resources("AWS::IAM::Policy"))


def test_grading_tools_get_kb_id_and_retrieve(templates):
    grading = _image_fns(templates.agent)["pokemanager.gateway.tools.grading_handler"]
    assert "KB_ID" in grading["Properties"]["Environment"]["Variables"]
    policies = templates.agent.find_resources("AWS::IAM::Policy")
    retrieve = [p for p in policies.values() if "bedrock:Retrieve" in json.dumps(p)]
    assert len(retrieve) == 1, "only the Grading target may retrieve from the knowledge base"
