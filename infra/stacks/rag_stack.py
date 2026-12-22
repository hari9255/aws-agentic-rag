import os

from aws_cdk import (
    CfnOutput, Duration, RemovalPolicy, Stack,
    aws_apigatewayv2 as apigw,
    aws_apigatewayv2_integrations as integrations,
    aws_bedrock as bedrock,
    aws_bedrockagentcore as agentcore,
    aws_ecr_assets as ecr_assets,
    aws_iam as iam,
    aws_lambda as _lambda,
    aws_s3 as s3,
    aws_s3_deployment as s3deploy,
    aws_s3vectors as s3vectors,
)
from constructs import Construct

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
EMBED_MODEL = "amazon.titan-embed-text-v2:0"
EMBED_DIM = 1024


class RagStack(Stack):
    def __init__(self, scope: Construct, cid: str, **kwargs) -> None:
        super().__init__(scope, cid, **kwargs)
        model_id = self.node.try_get_context("model_id") or "global.anthropic.claude-sonnet-4-5-20250929-v1:0"
        tavily_key = self.node.try_get_context("tavily_api_key")  # optional

        # ---------- Knowledge Base (S3 docs -> S3 Vectors) ----------
        docs = s3.Bucket(
            self, "DocsBucket", block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            enforce_ssl=True, removal_policy=RemovalPolicy.DESTROY, auto_delete_objects=True,
        )
        s3deploy.BucketDeployment(
            self, "SampleDocs", destination_bucket=docs,
            sources=[s3deploy.Source.asset(os.path.join(ROOT, "sample_docs"))],
        )
        vbucket = s3vectors.CfnVectorBucket(self, "VectorBucket")
        vindex = s3vectors.CfnIndex(
            self, "VectorIndex", vector_bucket_arn=vbucket.attr_vector_bucket_arn,
            data_type="float32", dimension=EMBED_DIM, distance_metric="cosine",
            index_name="kb-index",
            metadata_configuration=s3vectors.CfnIndex.MetadataConfigurationProperty(
                non_filterable_metadata_keys=["AMAZON_BEDROCK_TEXT", "AMAZON_BEDROCK_METADATA"]
            ),
        )

        kb_role = iam.Role(
            self, "KbRole", assumed_by=iam.ServicePrincipal(
                "bedrock.amazonaws.com",
                conditions={"StringEquals": {"aws:SourceAccount": self.account}},
            ),
        )
        kb_role.add_to_policy(iam.PolicyStatement(
            actions=["bedrock:InvokeModel"],
            resources=[f"arn:aws:bedrock:{self.region}::foundation-model/{EMBED_MODEL}"]))
        docs.grant_read(kb_role)
        kb_role.add_to_policy(iam.PolicyStatement(
            actions=["s3vectors:*"],
            resources=[vbucket.attr_vector_bucket_arn, vindex.attr_index_arn]))

        kb = bedrock.CfnKnowledgeBase(
            self, "KnowledgeBase", name="agentic-rag-kb", role_arn=kb_role.role_arn,
            knowledge_base_configuration=bedrock.CfnKnowledgeBase.KnowledgeBaseConfigurationProperty(
                type="VECTOR",
                vector_knowledge_base_configuration=bedrock.CfnKnowledgeBase.VectorKnowledgeBaseConfigurationProperty(
                    embedding_model_arn=f"arn:aws:bedrock:{self.region}::foundation-model/{EMBED_MODEL}",
                    embedding_model_configuration=bedrock.CfnKnowledgeBase.EmbeddingModelConfigurationProperty(
                        bedrock_embedding_model_configuration=bedrock.CfnKnowledgeBase.BedrockEmbeddingModelConfigurationProperty(
                            dimensions=EMBED_DIM, embedding_data_type="FLOAT32")),
                ),
            ),
            storage_configuration=bedrock.CfnKnowledgeBase.StorageConfigurationProperty(
                type="S3_VECTORS",
                s3_vectors_configuration=bedrock.CfnKnowledgeBase.S3VectorsConfigurationProperty(
                    index_arn=vindex.attr_index_arn),
            ),
        )
        kb.node.add_dependency(kb_role)
        data_source = bedrock.CfnDataSource(
            self, "DataSource", knowledge_base_id=kb.attr_knowledge_base_id, name="docs",
            data_source_configuration=bedrock.CfnDataSource.DataSourceConfigurationProperty(
                type="S3",
                s3_configuration=bedrock.CfnDataSource.S3DataSourceConfigurationProperty(
                    bucket_arn=docs.bucket_arn)),
        )

        # ---------- AgentCore Memory ----------
        # -c enable_memory=false deploys without it (e.g. while AWS still refuses CreateMemory).
        # -c enable_agentcore=false deploys everything except AgentCore (runtime and memory).
        enable_agentcore = str(self.node.try_get_context("enable_agentcore")).lower() != "false"
        enable_memory = (enable_agentcore
                         and str(self.node.try_get_context("enable_memory")).lower() != "false")
        memory = None
        if enable_memory:
            mem_role = iam.Role(self, "MemoryRole",
                                assumed_by=iam.ServicePrincipal("bedrock-agentcore.amazonaws.com"))
            mem_role.add_to_policy(iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=["arn:aws:bedrock:*::foundation-model/*",
                           f"arn:aws:bedrock:{self.region}:{self.account}:inference-profile/*"]))
            memory = agentcore.CfnMemory(
                self, "Memory", name="agentic_rag_memory", event_expiry_duration=30,
                memory_execution_role_arn=mem_role.role_arn,
                memory_strategies=[
                    agentcore.CfnMemory.MemoryStrategyProperty(
                        semantic_memory_strategy=agentcore.CfnMemory.SemanticMemoryStrategyProperty(
                            name="facts", namespaces=["/users/{actorId}/facts"])),
                    agentcore.CfnMemory.MemoryStrategyProperty(
                        user_preference_memory_strategy=agentcore.CfnMemory.UserPreferenceMemoryStrategyProperty(
                            name="preferences", namespaces=["/users/{actorId}/preferences"])),
                ],
            )

        # ---------- Agent runtime (container image) ----------
        runtime = None
        if enable_agentcore:
            image = ecr_assets.DockerImageAsset(
                self, "AgentImage", directory=os.path.join(ROOT, "agent"),
                platform=ecr_assets.Platform.LINUX_ARM64,
            )
            agent_role = iam.Role(self, "AgentRole",
                                  assumed_by=iam.ServicePrincipal(
                                      "bedrock-agentcore.amazonaws.com",
                                      conditions={"StringEquals": {"aws:SourceAccount": self.account}}))
            image.repository.grant_pull(agent_role)
            agent_role.add_to_policy(iam.PolicyStatement(
                actions=["ecr:GetAuthorizationToken"], resources=["*"]))
            agent_role.add_to_policy(iam.PolicyStatement(
                actions=["bedrock:InvokeModel", "bedrock:InvokeModelWithResponseStream"],
                resources=["arn:aws:bedrock:*::foundation-model/*",
                           f"arn:aws:bedrock:{self.region}:{self.account}:inference-profile/*"]))
            agent_role.add_to_policy(iam.PolicyStatement(
                actions=["bedrock:Retrieve"], resources=[kb.attr_knowledge_base_arn]))
            if memory:
                agent_role.add_to_policy(iam.PolicyStatement(
                    actions=["bedrock-agentcore:CreateEvent", "bedrock-agentcore:ListEvents",
                             "bedrock-agentcore:GetEvent", "bedrock-agentcore:ListSessions",
                             "bedrock-agentcore:RetrieveMemoryRecords",
                             "bedrock-agentcore:ListMemoryRecords", "bedrock-agentcore:GetMemory"],
                    resources=[memory.attr_memory_arn]))
            agent_role.add_to_policy(iam.PolicyStatement(
                actions=["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents",
                         "logs:DescribeLogStreams"],
                resources=[f"arn:aws:logs:{self.region}:{self.account}:log-group:/aws/bedrock-agentcore/runtimes/*"]))
            agent_role.add_to_policy(iam.PolicyStatement(
                actions=["xray:PutTraceSegments", "xray:PutTelemetryRecords"], resources=["*"]))

            env = {
                "KNOWLEDGE_BASE_ID": kb.attr_knowledge_base_id,
                "MODEL_ID": model_id,
            }
            if memory:
                env["MEMORY_ID"] = memory.attr_memory_id
            if tavily_key:
                env["TAVILY_API_KEY"] = tavily_key  # visible in CFN; prefer a secret store in prod

            runtime = agentcore.CfnRuntime(
                self, "AgentRuntime", agent_runtime_name="agentic_rag_agent", role_arn=agent_role.role_arn,
                agent_runtime_artifact=agentcore.CfnRuntime.AgentRuntimeArtifactProperty(
                    container_configuration=agentcore.CfnRuntime.ContainerConfigurationProperty(
                        container_uri=image.image_uri)),
                network_configuration=agentcore.CfnRuntime.NetworkConfigurationProperty(network_mode="PUBLIC"),
                environment_variables=env,
            )
            runtime.node.add_dependency(agent_role)

        # ---------- Lambda + HTTP API ----------
        fn = _lambda.Function(
            self, "InvokeAgentFn", runtime=_lambda.Runtime.PYTHON_3_12,
            handler="handler.lambda_handler",
            code=_lambda.Code.from_asset(os.path.join(ROOT, "lambda", "invoke_agent"),
                                         exclude=["requirements.txt", "__pycache__"]),
            timeout=Duration.seconds(120), memory_size=256,
        )
        if runtime:
            fn.add_environment("AGENT_RUNTIME_ARN", runtime.attr_agent_runtime_arn)
            fn.add_to_role_policy(iam.PolicyStatement(
                actions=["bedrock-agentcore:InvokeAgentRuntime"],
                resources=[runtime.attr_agent_runtime_arn, f"{runtime.attr_agent_runtime_arn}/*"]))

        api = apigw.HttpApi(self, "ChatApi", api_name="agentic-rag-api")
        api.add_routes(path="/chat", methods=[apigw.HttpMethod.POST],
                       integration=integrations.HttpLambdaIntegration("ChatIntegration", fn))
        cfn_stage = api.default_stage.node.default_child
        cfn_stage.default_route_settings = apigw.CfnStage.RouteSettingsProperty(
            throttling_burst_limit=20, throttling_rate_limit=10)

        CfnOutput(self, "ApiUrl", value=f"{api.api_endpoint}/chat")
        CfnOutput(self, "KnowledgeBaseId", value=kb.attr_knowledge_base_id)
        CfnOutput(self, "DataSourceId", value=data_source.attr_data_source_id)
        CfnOutput(self, "DocsBucketName", value=docs.bucket_name)
        if runtime:
            CfnOutput(self, "AgentRuntimeArn", value=runtime.attr_agent_runtime_arn)
