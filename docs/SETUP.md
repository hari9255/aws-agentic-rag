# Setup guide: deploy the agentic RAG app to AWS (ap-south-1)

This repeats the setup from an empty AWS account to a working `POST /chat` endpoint.
Screenshots show account `909096719717`; yours will have your own account ID.

```
git push -> GitHub Actions -> cdk deploy -> API Gateway -> Lambda -> AgentCore Runtime
                                                      Knowledge Base (S3 + S3 Vectors), Memory
```

## Contents

1. [Check your quotas](#1-check-your-quotas)
2. [Get the code](#2-get-the-code-into-your-own-repository)
3. [Bootstrap CDK](#3-bootstrap-cdk-once-per-account-and-region)
4. [Create the GitHub deploy role](#4-create-the-role-github-actions-uses)
5. [Deploy](#5-deploy)
6. [Check it works](#6-check-it-works)
7. [Ask AWS to enable AgentCore](#7-ask-aws-to-enable-the-account)
8. [Add AgentCore](#8-add-agentcore)

[Troubleshooting](#troubleshooting) | [Remove everything](#remove-everything)

## Status on 2026-12-22

| Part | State |
|---|---|
| API Gateway, Lambda, S3, Knowledge Base | Deployed |
| Agent (AgentCore Runtime and Memory) | Not deployed: account quotas are 0 |
| Documents loaded into the Knowledge Base | Not yet |
| AWS support case `179794708200258` | Filed, waiting for AWS |

## Before you start

- An AWS account that has finished verification. New accounts can take up to two days, and
  CloudShell stays blocked until then. This guide uses only the console, so it does not need CloudShell.
- [GitHub CLI](https://cli.github.com) signed in (`gh auth login`), plus Git and Node.js 22 or later.
- AWS console region set to **Asia Pacific (Mumbai) ap-south-1**.

## 1. Check your quotas

Open **Service Quotas** (`ap-south-1`) and compare *Applied account-level quota value* with the default.

**Amazon Bedrock:** search `tokens per minute for Anthropic Claude Sonnet 4.5`.

![Bedrock quota showing 0 applied](images/13-quota-bedrock.jpg)

**Amazon Bedrock AgentCore:** search `Active Session Workloads`.

![AgentCore quota showing 0 applied](images/14-quota-agentcore.jpg)

If the applied value is 0, as above, the agent cannot run. You can still deploy the Lambda (step 5,
option A) and ask AWS to enable the account (step 7).

## 2. Get the code into your own repository

To start a new repository from a copy of this code:

```bash
git clone https://github.com/hari9255/aws-agentic-rag.git
cd aws-agentic-rag
git remote remove origin
gh repo create <new-repo-name> --private --source . --remote origin --push
```

When the push finishes, the repository page on GitHub shows the code.

![Repository on GitHub](images/15-github-repo.jpg)

The first run tests the code and skips the deploy job, because no deploy role is set yet.

To deploy to the same AWS account again from this same repository, skip to step 5.

## 3. Bootstrap CDK (once per account and region)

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

## 4. Create the role GitHub Actions uses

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

## 5. Deploy

Tell GitHub which role to use:

```bash
gh variable set AWS_DEPLOY_ROLE_ARN --body <RoleArn>
```

The variables are listed under **Settings > Secrets and variables > Actions > Variables**, where you
can also add or edit them instead of using `gh`. The screenshot also shows `ENABLE_AGENTCORE`, which
option A adds.

![Repository variables](images/16-github-variables.jpg)

Then pick one option.

**Option A: Lambda only**, while AgentCore is not enabled. This is what is deployed now.

```bash
gh variable set ENABLE_AGENTCORE --body false
gh workflow run ci
gh run watch
```

**Option B: everything**, when your quotas are above 0.

```bash
gh workflow run ci
gh run watch
```

Instead of `gh workflow run ci`, you can open **Actions > ci > Run workflow** and keep the `main` branch.

![Run workflow button](images/17-github-run-workflow.jpg)

A successful run shows green ticks on both `test` and `deploy`.

![Successful workflow run](images/18-github-run-success.jpg)

After this, every push to `main` deploys automatically.

When the run succeeds, **CloudFormation > AgenticRagStack > Outputs** shows the API address.

![Stack outputs](images/08-stack-outputs.jpg)

**Lambda > Functions** lists three functions. `InvokeAgentFn` serves the API; the other two are CDK helpers.

![Lambda functions](images/09-lambda-functions.jpg)

Its overview shows API Gateway as the trigger.

![Lambda function with API Gateway trigger](images/10-lambda-api-trigger.jpg)

## 6. Check it works

```bash
curl -X POST <ApiUrl> -H 'content-type: application/json' \
  -d '{"message":"How many remote days are allowed?","user_id":"alice"}'
```

| Deployment | Expected response |
|---|---|
| Option A (verified on 2026-12-22) | `503 {"error": "Agent is not deployed yet"}` |
| Option B (not yet verified) | `200` with `answer`, `sources`, `session_id` |

The endpoint has no authentication. Once the agent is deployed, anyone with the URL can use it at
your cost, so keep it private or add an authorizer.

## 7. Ask AWS to enable the account

Needed only if the quotas in step 1 are 0. Open **Support Center**, describe the problem, then choose
**Create a case** with these values:

| Field | Value |
|---|---|
| Case type | Account and billing |
| Service | Account Activation |
| Category | Account Verification |
| Severity | General question |
| Contact | Web |

![Support case form](images/11-support-case-form.jpg)

Description used for this account (replace the account ID and request IDs with yours):

> My new account 909096719717 has applied quotas of 0 in ap-south-1 for Amazon Bedrock AgentCore
> (for example Active Session Workloads, default 2,500) and Amazon Bedrock Claude Sonnet 4.5
> (requests and tokens per minute). CreateMemory returns AccessDenied (request ID
> 7ce7aefa-af5d-4ccd-81e0-33aa5e1e7bef) and CreateAgentRuntime returns "maxAgents limit exceeded"
> (request ID 6e95dfc4-96b6-4a19-b379-e45f2b73dfe1). CloudShell shows AccountNotVerified. Please
> complete account verification and enable these services with their default quotas.

The case then appears under **Support Cases**.

![Support case history](images/12-support-case-history.jpg)

## 8. Add AgentCore

When AWS confirms and the quotas in step 1 are above 0:

```bash
gh variable delete ENABLE_AGENTCORE
gh workflow run ci
gh run watch
```

The run then adds the agent and memory, loads `sample_docs/` into the Knowledge Base and calls the
API. This step has not been run yet.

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
