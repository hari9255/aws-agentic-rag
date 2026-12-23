import os

from aws_cdk import (
    CfnOutput, Duration, RemovalPolicy, Stack,
    aws_apigatewayv2 as apigw,
    aws_apigatewayv2_integrations as integrations,
    aws_ecr_assets as ecr_assets,
    aws_iam as iam,
    aws_lambda as _lambda,
    aws_logs as logs,
    aws_rds as rds,
    aws_s3 as s3,
    aws_s3_notifications as s3n,
    aws_secretsmanager as secretsmanager,
)
from constructs import Construct

APP_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "app"))
SECRETS = {
    "ANTHROPIC_SECRET": "agentic-rag/anthropic-api-key",
    "API_TOKEN_SECRET": "agentic-rag/api-token",
    "ADMIN_TOKEN_SECRET": "agentic-rag/admin-token",
}


class RagStack(Stack):
    def __init__(self, scope: Construct, cid: str, **kwargs) -> None:
        super().__init__(scope, cid, **kwargs)
        model_id = self.node.try_get_context("model_id") or "claude-opus-5-6"

        # ---------- Documents bucket (kept when the stack is deleted) ----------
        bucket = s3.Bucket(
            self, "DocsBucket",
            bucket_name=f"agentic-rag-docs-{self.account}-{self.region}",
            block_public_access=s3.BlockPublicAccess.BLOCK_ALL,
            encryption=s3.BucketEncryption.S3_MANAGED,
            enforce_ssl=True,
            removal_policy=RemovalPolicy.RETAIN_ON_UPDATE_OR_DELETE,
        )

        # ---------- Aurora PostgreSQL + pgvector (express configuration) ----------
        cluster = rds.CfnDBCluster(
            self, "Database",
            db_cluster_identifier="agentic-rag-db",
            engine="aurora-postgresql",
            serverless_v2_scaling_configuration=rds.CfnDBCluster.ServerlessV2ScalingConfigurationProperty(
                min_capacity=0, max_capacity=4, seconds_until_auto_pause=300),
        )
        # Newer than this CDK version: no VPC, IAM sign-in only, writer instance created for us.
        cluster.add_property_override("WithExpressConfiguration", True)
        cluster.apply_removal_policy(RemovalPolicy.DESTROY)

        def db_access(user):
            return iam.PolicyStatement(
                actions=["rds-db:connect"],
                resources=[f"arn:aws:rds-db:{self.region}:{self.account}:dbuser:"
                           f"{cluster.attr_db_cluster_resource_id}/{user}"])

        # ---------- Lambdas: one Docker image, three handlers ----------
        def function(name, handler, secrets, db_user, timeout, environment):
            fn = _lambda.DockerImageFunction(
                self, name,
                code=_lambda.DockerImageCode.from_image_asset(
                    APP_DIR, cmd=[handler], platform=ecr_assets.Platform.LINUX_AMD64),
                architecture=_lambda.Architecture.X86_64,
                memory_size=2048,
                timeout=Duration.seconds(timeout),
                log_group=logs.LogGroup(
                    self, f"{name}Logs", retention=logs.RetentionDays.TWO_WEEKS,
                    removal_policy=RemovalPolicy.DESTROY),
                environment={
                    "DB_HOST": cluster.attr_endpoint_address,
                    "DB_USER": db_user,
                    **{key: SECRETS[key] for key in secrets},
                    **environment,
                },
            )
            for key in secrets:
                secretsmanager.Secret.from_secret_name_v2(
                    self, f"{name}{key}", SECRETS[key]).grant_read(fn)
            fn.add_to_role_policy(db_access(db_user))
            return fn

        chat = function("ChatFunction", "chat.handler",
                        ["ANTHROPIC_SECRET", "API_TOKEN_SECRET"], "rag_reader", 29,
                        {"MODEL_ID": model_id, "WEB_SEARCH": "true"})
        upload = function("UploadFunction", "upload.handler",
                          ["ADMIN_TOKEN_SECRET"], "rag_reader", 29,
                          {"DOCS_BUCKET": bucket.bucket_name})
        ingest = function("IngestFunction", "ingest.handler", [], "postgres", 600,
                          {"DOCS_BUCKET": bucket.bucket_name})

        bucket.grant_put(upload, "documents/*")
        bucket.grant_read(ingest)
        for event in (s3.EventType.OBJECT_CREATED, s3.EventType.OBJECT_REMOVED):
            bucket.add_event_notification(
                event, s3n.LambdaDestination(ingest), s3.NotificationKeyFilter(prefix="documents/"))

        # ---------- HTTP API ----------
        api = apigw.HttpApi(self, "Api", api_name="agentic-rag-api")
        api.add_routes(path="/chat", methods=[apigw.HttpMethod.POST],
                       integration=integrations.HttpLambdaIntegration("ChatIntegration", chat))
        api.add_routes(path="/documents",
                       methods=[apigw.HttpMethod.POST, apigw.HttpMethod.GET],
                       integration=integrations.HttpLambdaIntegration("UploadIntegration", upload))
        stage = api.default_stage.node.default_child
        stage.default_route_settings = apigw.CfnStage.RouteSettingsProperty(
            throttling_burst_limit=5, throttling_rate_limit=2)

        CfnOutput(self, "ApiUrl", value=api.api_endpoint)
        CfnOutput(self, "DocsBucketName", value=bucket.bucket_name)
        CfnOutput(self, "DatabaseEndpoint", value=cluster.attr_endpoint_address)
