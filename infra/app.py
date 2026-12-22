import aws_cdk as cdk
from stacks.rag_stack import RagStack

app = cdk.App()
RagStack(app, "AgenticRagStack", env=cdk.Environment(
    account=app.node.try_get_context("account") or None,
    region=app.node.try_get_context("region") or "ap-south-1",
))
app.synth()
