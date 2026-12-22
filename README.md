# Agentic RAG on AWS (Lambda + Bedrock AgentCore)

```
Client -> API Gateway (HTTP API, POST /chat) -> Lambda -> AgentCore Runtime (Strands agent)
                                                            |- Bedrock Knowledge Base (S3 docs -> S3 Vectors)  [RAG]
                                                            |- Web search (DuckDuckGo, or Tavily if key set)
                                                            '- AgentCore Memory (session events + long-term facts/preferences)
```

## Layout
- `lambda/invoke_agent/` – Lambda that validates input and calls `InvokeAgentRuntime`
- `agent/` – agent container (Strands, tools, memory) deployed to AgentCore Runtime (ARM64)
- `infra/` – CDK (Python) stack for everything above
- `sample_docs/` – uploaded to the KB bucket on deploy
- `tests/` – unit tests (boto3 mocked)

## Prerequisites
AWS credentials, Docker (builds the ARM64 agent image), Node + `npm i -g aws-cdk`, Python 3.12,
Bedrock model access for Claude Sonnet 4.5 and Titan Text Embeddings V2 in your region (default `ap-south-1`).

## Deploy
```bash
make install && make test && make lint
cd infra && cdk bootstrap && cdk deploy            # optional: -c tavily_api_key=... -c model_id=...
```
Then ingest the docs (outputs give the IDs):
```bash
aws bedrock-agent start-ingestion-job --knowledge-base-id <KnowledgeBaseId> --data-source-id <DataSourceId>
```
Chat (reuse `session_id` for short-term memory; `user_id` scopes long-term memory):
```bash
curl -X POST <ApiUrl> -H 'content-type: application/json' \
  -d '{"message":"How many remote days are allowed?","user_id":"alice","session_id":"alice-session-0000000000000000001"}'
```

## CI/CD (GitHub Actions)
Step-by-step console guide with screenshots: [docs/SETUP.md](docs/SETUP.md).

Pushes to `main` run lint, tests and `cdk synth`, then deploy, ingest the docs and smoke-test the API.
The deploy job is skipped until `AWS_DEPLOY_ROLE_ARN` is set. One-time setup, in AWS CloudShell (`ap-south-1`):
```bash
npx -y aws-cdk bootstrap aws://$(aws sts get-caller-identity --query Account --output text)/ap-south-1
aws cloudformation deploy --stack-name agentic-rag-github-oidc --template-file github-oidc.yaml \
  --capabilities CAPABILITY_NAMED_IAM --parameter-overrides SubjectPrefix=<prefix>
aws cloudformation describe-stacks --stack-name agentic-rag-github-oidc --query "Stacks[0].Outputs"
```
The template is `infra/github-oidc.yaml`. Then set the repository variable:
`gh variable set AWS_DEPLOY_ROLE_ARN --body <RoleArn>`.

## Notes / caveats
- HTTP API has a hard **30 s integration timeout**; slow agent turns will return 503 though the Lambda allows 120 s. For longer turns use a Lambda Function URL or WebSocket/streaming.
- The API is **unauthenticated** (throttled to 10 rps). Add a JWT/IAM authorizer before exposing it.
- Long-term memory records are extracted asynchronously (typically within a minute or two) after events are saved.
- Passing `tavily_api_key` as CDK context stores it in the CloudFormation template; use Secrets Manager for production.
