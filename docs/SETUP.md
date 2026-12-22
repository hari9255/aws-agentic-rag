# Setup guide: deploy the agentic RAG app to AWS (ap-south-1)

This repeats the setup from an empty AWS account to a working `POST /chat` endpoint.
Screenshots show account `909096719717`; yours will have your own account ID.

```
git push -> GitHub Actions -> cdk deploy -> API Gateway -> Lambda -> AgentCore Runtime
                                                      Knowledge Base (S3 + S3 Vectors), Memory
```

## Before you start

- An AWS account that has finished verification. New accounts can take up to two days, and
  CloudShell stays blocked until then. This guide uses only the console, so it does not need CloudShell.
- [GitHub CLI](https://cli.github.com) signed in (`gh auth login`), plus Git and Node.js 22 or later.
- AWS console region set to **Asia Pacific (Mumbai) ap-south-1**.

## Before you deploy: check your quotas

In **Service Quotas** (`ap-south-1`), compare *Applied account-level quota value* with the default:

- **Amazon Bedrock:** search `Sonnet 4.5`; the *Global cross-region* requests and tokens per minute must not be 0.
- **Amazon Bedrock AgentCore:** *Active Session Workloads per Account* must not be 0.

If they are 0, the deployment cannot work yet. Ask AWS Support to enable them first.

## 1. Get the code into your own repository

To start a new repository from a copy of this code:

```bash
git clone https://github.com/hari9255/aws-agentic-rag.git
cd aws-agentic-rag
git remote remove origin
gh repo create <new-repo-name> --private --source . --remote origin --push
```

The first run tests the code and skips the deploy job, because no deploy role is set yet.

To deploy to the same AWS account again from this same repository, skip to step 4.

## 2. Bootstrap CDK (once per account and region)

Create the bootstrap template file:

```bash
npx -y aws-cdk bootstrap --show-template > cdk-bootstrap.yaml
```

Open **CloudFormation > Create stack**. Choose **Upload a template file** and pick `cdk-bootstrap.yaml`.

![Upload the bootstrap template](images/01-bootstrap-upload.jpg)

Name the stack exactly `CDKToolkit` and keep every parameter at its default.

![Stack name](images/02-bootstrap-stack-name.jpg)

On **Configure stack options**, tick the IAM acknowledgement, then **Next** and **Submit**.

![IAM acknowledgement](images/03-bootstrap-acknowledge.jpg)

Wait for `CREATE_COMPLETE` (about two minutes; use the refresh button).

![Bootstrap complete](images/04-bootstrap-complete.jpg)

> The default bootstrap deploys with administrator rights. Anyone who can push to `main`
> can therefore change anything in this AWS account.

## 3. Create the role GitHub Actions uses

GitHub signs in to AWS with short-lived credentials (OIDC), so no access keys are stored.

Get your repository's subject prefix:

```bash
gh api repos/<owner>/<repo>/actions/oidc/customization/sub
```

Copy `sub_claim_prefix`, for example `repo:name@123/repo@456`. If the response has no
`sub_claim_prefix`, use `repo:<owner>/<repo>`.

Create another stack and upload [`infra/github-oidc.yaml`](../infra/github-oidc.yaml).

![Upload the role template](images/05-oidc-upload.jpg)

Name it `agentic-rag-github-oidc` and paste the prefix into **SubjectPrefix**. Leave
**ExistingProviderArn** empty unless **IAM > Identity providers** already lists
`token.actions.githubusercontent.com`; in that case paste its ARN.

![Role parameters](images/06-oidc-parameters.jpg)

Tick the acknowledgement, submit, then copy **RoleArn** from the **Outputs** tab.

![Role ARN](images/07-oidc-outputs.jpg)

The role name is fixed, so an account holds one of these stacks. To connect a different
repository, update this stack with the new prefix instead of creating a second one.

## 4. Deploy

```bash
gh variable set AWS_DEPLOY_ROLE_ARN --body <RoleArn>
gh workflow run ci
gh run watch
```

After this, every push to `main` deploys automatically. The workflow runs the tests, deploys the
stack, loads `sample_docs/` into the Knowledge Base and calls the API.

## 5. Check it works

> **Not yet verified.** No deployment had succeeded as of 2026-12-22 because of account limits (see
> Troubleshooting), so the steps in this section have not been run against a live endpoint.

A green run means the smoke test got an answer. The URL is the `ApiUrl` output of
**CloudFormation > AgenticRagStack > Outputs** (`ap-south-1`).

```bash
curl -X POST <ApiUrl> -H 'content-type: application/json' \
  -d '{"message":"How many remote days are allowed?","user_id":"alice"}'
```

The endpoint has no authentication. Anyone with the URL can use it at your cost, so keep it
private or add an authorizer.

## Deploy Lambda first, add AgentCore later

While AgentCore is not enabled, deploy only the API, Lambda and document storage:

```bash
gh variable set ENABLE_AGENTCORE --body false
gh workflow run ci
```

This was verified on 2026-12-22: `POST /chat` answers `503 {"error": "Agent is not deployed yet"}`.
Documents are not ingested in this mode.

To add AgentCore once AWS has raised the quotas:

```bash
gh variable delete ENABLE_AGENTCORE
gh workflow run ci
```

That second step has not been run yet.

### Asking AWS to enable the account

Open **Support Center > Create case** with case type *Account and billing*, service *Account
Activation*, category *Account Verification*. Include the zero quotas and any error request IDs.
The case for this account is `179794708200258`.

## Troubleshooting

### `Access Denied during CreateMemory ... Contact customer support`

Seen on a new account whose verification had not finished. CloudShell showed this at the same time:

![Account verification in progress](images/00-account-not-verified.jpg)

The likely cause is the pending verification. Wait until CloudShell opens (AWS says up to two days),
then re-run the deployment:

```bash
gh workflow run ci
```

If it still fails after that, open an AWS Support case and quote the error and its Request ID.
CDK removes the rolled-back `AgenticRagStack` itself on the next deploy.

### `maxAgents limit exceeded for account`

AgentCore Runtime is not enabled for the account. On 2026-12-22 the applied quotas were 0 for
AgentCore sessions (default 2,500) and for Claude Sonnet 4.5 requests and tokens per minute
(defaults 10,000 and 5,000,000). Only AWS can lift this; changing the code does not help.

### Deploying without memory

If only `CreateMemory` is refused, `gh variable set ENABLE_MEMORY --body false` deploys without
conversation or long-term memory. Run `gh variable delete ENABLE_MEMORY` to turn it back on.

## Remove everything

Delete the `AgenticRagStack` stack first, then `agentic-rag-github-oidc` if you no longer need
GitHub deployments. Keep `CDKToolkit` if other CDK apps use it; its S3 bucket and ECR repository
keep the uploaded build files and are not removed automatically.
