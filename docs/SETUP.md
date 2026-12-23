# Setup guide: agentic RAG on AWS, from zero

Containerized Lambdas, the Claude API (key in Secrets Manager), pgvector on Aurora, S3 and API Gateway, deployed by
GitHub Actions. Region: **Mumbai (`ap-south-1`)**.

```
UPLOAD  you    -> POST /documents -> upload Lambda -> S3 -> ingest Lambda -> pgvector
QUERY   client -> POST /chat      -> chat Lambda -> pgvector + Claude -> answer with sources
```

The screenshots come from the first build on 2026-12-23. They show that account's ID and name; blur them before
making the repository public. Your IDs, addresses and role names will differ.

**Verified on 2026-12-23:** upload, listing and a question with a cited answer all worked on the live API.

**Order:** 1 tools, 2 code, 3 CDK bootstrap, 4 deploy role, 5 database, 6 GitHub variables, 7 deploy, 8 secrets,
9 use it, 10 check, 11 remove.

**Redoing this in the same AWS account?** The names are fixed, so do [step 11](#11-remove-everything) first.

## 1. Tools and accounts

- Git, [GitHub CLI](https://cli.github.com), Node 22+, Python 3.12. Docker is **not** needed: GitHub builds the image.
- `gh auth login`, then `gh auth status` should list the `repo` and `workflow` scopes.
- An AWS account signed in at the console, with the region set to **Asia Pacific (Mumbai)**.
- A Claude Console account at <https://platform.claude.com> with credit and a spend limit.

## 2. Get the code into your own repository

```powershell
git clone https://github.com/hari9255/aws-agentic-rag.git aws-agentic-rag-manual
```

```powershell
Set-Location aws-agentic-rag-manual
```

```powershell
Remove-Item -Recurse -Force .git
```

```powershell
git init -b main
```

```powershell
git add .
```

```powershell
git commit -m "Initial commit"
```

```powershell
gh repo create aws-agentic-rag-manual --private --source . --push
```

The first push runs the tests only. Deployment is skipped until step 6.

## 3. CDK bootstrap (once per account and region)

Create the template. Use `cmd /c`, because `>` in Windows PowerShell writes a file CloudFormation cannot read.

```powershell
cmd /c "npx -y aws-cdk bootstrap --show-template > cdk-bootstrap.yaml"
```

In the console open **CloudFormation > Create stack**, choose **Upload a template file**, pick `cdk-bootstrap.yaml`.

![Upload the bootstrap template](images/01-bootstrap-upload.jpg)

Stack name must be exactly `CDKToolkit`. Leave the parameters as they are.

![Stack name](images/02-bootstrap-stack-name.jpg)

On the options page tick the IAM acknowledgement, then **Next** and **Submit**.

![Acknowledge IAM](images/03-bootstrap-acknowledge.jpg)

Wait for `CREATE_COMPLETE` (about 2 minutes). Use the refresh button.

![Bootstrap complete](images/04-bootstrap-complete.jpg)

## 4. Role that lets GitHub deploy

Get your repository's identifier. Copy the output exactly: it contains numbers you cannot guess.

```powershell
gh api repos/<your-user>/aws-agentic-rag-manual/actions/oidc/customization/sub -q .sub_claim_prefix
```

Create another stack and upload `infra/github-oidc.yaml`.

![Upload the role template](images/05-oidc-upload.jpg)

Stack name `agentic-rag-github-oidc`, **SubjectPrefix** = the output above. Leave **ExistingProviderArn** empty, unless
the account already has the GitHub identity provider (IAM > Identity providers).

![Parameters](images/06-oidc-parameters.jpg)

Tick the acknowledgement and submit. When complete, open **Outputs** and copy **RoleArn**.

![Role ARN](images/07-oidc-outputs.jpg)

The role accepts only the `main` branch of your repository. Through the CDK roles it has administrator rights, so
anyone who can push to `main` effectively controls the account.

## 5. Create the database

This is done by hand because CloudFormation failed twice with `ServiceInternalError` while the console worked.

Open **Aurora and RDS > Databases > Create database > Express configuration**. Expand **Configuration details**,
change **DB cluster identifier** to `agentic-rag-db` and keep everything else.

![Express settings](images/08-database-express.jpg)

Choose **Create database**. It is ready in under a minute.

![Database created](images/09-database-created.jpg)

Note two values. **Configuration** tab > **Resource ID** (starts with `cluster-`):

![Resource ID](images/10-database-resource-id.jpg)

**Connectivity & security** tab > **Endpoints** > the **writer** endpoint (without `-ro-`):

![Endpoint](images/11-database-endpoint.jpg)

You do not create tables or enable pgvector: the ingest Lambda does that on the first file.

## 6. GitHub variables

Run these in your repository folder.

```powershell
gh variable set AWS_DEPLOY_ROLE_ARN --body "<RoleArn from step 4>"
```

```powershell
gh variable set DB_ENDPOINT --body "<writer endpoint from step 5>"
```

```powershell
gh variable set DB_RESOURCE_ID --body "<Resource ID from step 5>"
```

```powershell
gh variable list
```

## 7. Deploy

```powershell
gh workflow run ci
```

```powershell
gh run watch
```

Or on GitHub: **Actions > ci > Run workflow**.

![Run workflow button](images/14-github-run-workflow.jpg)

About 5 minutes. `test` and `deploy` must both be green. The deploy builds the image, creates the resources, uploads
the sample handbook and checks that both APIs answer `401` without a token. Find your API address with:

```powershell
gh run view --log | Select-String "ApiUrl"
```

Three of the functions are yours (chat, upload, ingest); the fourth is a CDK helper for S3 notifications.

![Lambda functions](images/16-lambda-functions.jpg)

API routes:

![API routes](images/17-api-routes.jpg)

The sample file in S3:

![S3 documents](images/18-s3-documents.jpg)

Check it was indexed: **CloudWatch > Log groups > AgenticRagStack-IngestFunctionLogs... > Search log group**. Look for
`indexed s3://.../company_handbook.md (1 chunks)`.

![Ingest log](images/15-ingest-log.jpg)

## 8. Secrets

**One secret** named `aws_rag_tokens` holds three key/value pairs. Never put the values in code, GitHub or a chat.

| Key | Value |
|---|---|
| `anthropic-api-key` | API key from the Claude Console (**API keys > Create key**) |
| `api-token` | a random string; your clients send it |
| `admin-token` | a different random string; you send it to upload |

The app recognises the keys by name, ignoring case and punctuation: one containing `anthropic`, one containing `admin`,
and one other containing `token`.

Make a random string (run twice):

```powershell
$b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b); [Convert]::ToBase64String($b)
```

**Secrets Manager > Store a new secret > Other type of secret > Key/value**. Add the three rows (**Add row**), then
**Next**, name it `aws_rag_tokens`, **Next**, **Next**, **Store**. Red messages about DocumentDB can be ignored.

![Secret type](images/12-secret-type-plaintext.jpg)

(The screenshot shows the Plaintext tab; use the **Key/value** tab next to it.)

When done, the list shows the one secret:

![Secret list](images/19-secret-list.jpg)

In the Claude Console also allow **web search** for the organization. If you do not want web search, set
`"WEB_SEARCH": "false"` in `infra/stacks/rag_stack.py`, otherwise questions fail.

## 9. Use it

Quickest test, from the repository folder. It asks for the two tokens without showing them, uploads the sample file,
lists documents and asks a question. Pass your own address with `-Api`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\test.ps1 -Api "https://<your-id>.execute-api.ap-south-1.amazonaws.com"
```

To copy a token: **Secrets Manager > aws_rag_tokens > Retrieve secret value**.

Or call the APIs one by one:

```powershell
$api = "https://<your-id>.execute-api.ap-south-1.amazonaws.com"
```

```powershell
$token = Read-Host "api-token"
```

```powershell
$admin = Read-Host "admin-token"
```

Ask a question:

```powershell
Invoke-RestMethod -Method Post -Uri "$api/chat" -Headers @{"x-api-token"=$token} -ContentType "application/json" -Body '{"message":"How many remote days are allowed?"}'
```

The answer should say 3 days and name `company_handbook.md` as the source.

Upload a file (`.md`, `.txt` or `.pdf`, up to 4 MB):

```powershell
curl.exe -X POST "$api/documents?filename=handbook.pdf&category=hr" -H "x-admin-token: $admin" -H "content-type: application/octet-stream" --data-binary "@handbook.pdf"
```

See what is indexed:

```powershell
(Invoke-RestMethod -Uri "$api/documents" -Headers @{"x-admin-token"=$admin}).documents
```

Files up to 10 MB can be added in the S3 console under `documents/<category>/`. Deleting a file there removes it from
search.

## 10. If something fails

| What you see | Meaning and fix |
|---|---|
| Deploy step says `Set the DB_ENDPOINT repository variable` | do step 6 |
| `Not authorized to perform sts:AssumeRoleWithWebIdentity` | wrong SubjectPrefix, or not on `main`; update the stack from step 4 |
| `401` | wrong or missing token header |
| `503 Database is waking up` | the database paused after 5 idle minutes; retry after 15 to 30 seconds |
| `504` or `Service Unavailable` | first request after a deploy or long pause is slow; retry |
| `500` from `/chat` | usually the secret or one of its keys is missing or misnamed; the chat log group names the keys it found |
| `502 Claude API call failed` | bad API key, no credit, or web search not allowed |
| a file shows `failed` | read its `error`; scanned PDFs have no selectable text |

Logs: **CloudWatch > Log groups > AgenticRagStack-...**

To rebuild the index, open the ingest function, **Test** tab, and send `{"reindex": true}`.

## 11. Remove everything

In this order:

1. CloudFormation: delete `AgenticRagStack`.
2. RDS: delete the writer instance, then the cluster `agentic-rag-db` (no final snapshot).
3. S3: **Empty**, then **Delete** `agentic-rag-docs-<account>-ap-south-1`. The stack keeps it on purpose.
4. Secrets Manager: delete `aws_rag_tokens`.
5. CloudFormation: delete `agentic-rag-github-oidc`, then `CDKToolkit`.
6. Delete the leftover `cdk-hnb659fds-*` bucket and ECR repository, the `cf-templates-*` bucket and leftover log groups.
7. `gh variable delete AWS_DEPLOY_ROLE_ARN` (and `DB_ENDPOINT`, `DB_RESOURCE_ID`).

## Costs

The database charges only while running ($0.18 per capacity unit per hour) plus storage; Claude is billed by
Anthropic per use; the secret costs a little per month; container images are stored in ECR.
