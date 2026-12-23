# Plan: containerized Lambda with the Anthropic API and pgvector

## Target

```
UPLOAD  you    -> POST /documents (with the file) -> upload Lambda -> S3 -> ingest Lambda -> embeddings -> pgvector

QUERY   client -> POST /chat -> chat Lambda -> search pgvector -> Claude -> answer with sources

git push -> GitHub Actions -> tests -> docker build -> ECR -> cdk deploy
```

All three Lambdas use the same Docker image and sit behind one HTTP API.

No Bedrock and no AgentCore, so the zero limits on this account do not block it.

## Assumptions

| Topic | Choice |
|---|---|
| Region | ap-south-1 |
| Repository | the existing `hari9255/aws-agentic-rag`, work on branch `lambda-container`, merge to `main` to deploy |
| Infrastructure | CDK (Python), deployed by GitHub Actions with OIDC, as before |
| Image | `public.ecr.aws/lambda/python:3.12`, x86_64 |
| Model | `claude-opus-5-6`, set by the `MODEL_ID` environment variable |
| Vector database | Aurora PostgreSQL Serverless v2 with `pgvector`, express configuration, 0 to 4 capacity units, **created by hand in the console** (CloudFormation fails for it on this account) |
| Database access | `psycopg` through Aurora's internet access gateway with a 15-minute IAM token; no VPC, NAT gateway or database password |
| Embeddings | `BAAI/bge-small-en-v1.5` (384 numbers per chunk) run inside the container with `fastembed`; no extra API key |
| Conversation memory | none in this version: each request stands alone |
| Access control | separate tokens for admin (`x-admin-token`) and clients (`x-api-token`), checked by the Lambda |

## APIs

| API | Who | Header | Purpose |
|---|---|---|---|
| `POST /documents` | you (admin) | `x-admin-token` | upload one file |
| `GET /documents` | you (admin) | `x-admin-token` | list files and whether each is indexed |
| `POST /chat` | client | `x-api-token` | ask a question |

**Upload**

1. Send the file as the body of one request:
   `POST /documents?filename=handbook.pdf&category=hr`.
2. The upload Lambda checks the token, name, type and size, writes the file to `documents/hr/handbook.pdf` in S3 and
   replies `202` with that `key`.
3. S3 starts the ingest Lambda. `GET /documents` shows `indexed` or `failed` with the reason.

The limit is 4 MB per file: a Lambda request can hold 6 MB, and the file grows by a third when encoded on the way.

Uploading the same category and filename again replaces the file.

**Query**

`POST /chat` with `{"message": "..."}` returns `{"answer": "...", "sources": [...]}`.

Errors: `400` bad input, `401` wrong token, `413` file too large, `429` rate limited, `502` Claude call failed,
`503` database waking up, `504` out of time.

## Secrets

**As built:** one secret, `aws_rag_tokens`, with three key/value pairs, in place of the three secrets below.

Three secrets, created by hand in the Secrets Manager console and never written to code, GitHub or chat:

- `agentic-rag/anthropic-api-key`: the key from the Claude Console
- `agentic-rag/api-token`: a long random string that chat clients send
- `agentic-rag/admin-token`: a different one for uploading, so clients cannot add documents

The database has no password secret, because it accepts IAM sign-in only.

CDK refers to the secrets by name and lets each Lambda read only the ones it needs. A Lambda reads them on a cold start and
caches them for 5 minutes.

## Code changes

| Path | Change |
|---|---|
| `app/Dockerfile`, `app/requirements.txt` | new: Lambda image with `anthropic`, pinned |
| `app/chat.py` | `POST /chat`: input checks, token check, error mapping |
| `app/upload.py` | `POST` and `GET /documents`: check the filename, type and size, write the file to S3, list status |
| `app/agent.py` | Claude tool loop: at most 4 rounds, with a time limit, `effort: low`, refusal fallbacks on |
| `app/embeddings.py` | turn text into vectors; the model is downloaded while the image is built |
| `app/search.py` | find the closest chunks with a pgvector cosine query |
| `app/ingest.py` | create the extension and table, read the file from S3, split it into chunks, store them |
| `app/aws_secrets.py` | read and cache the three secrets |
| `infra/stacks/rag_stack.py` | replace with `DockerImageFunction` for chat, upload and ingest, Aurora cluster with `WithExpressConfiguration`, HTTP API, secret and database access, log retention |
| `.github/workflows/ci.yml` | remove ARM emulation and AgentCore flags; upload `sample_docs/` to the bucket after deploying; check that both APIs return `401` without a token |
| `infra/github-oidc.yaml` | replace the Bedrock ingestion permissions with permission to upload to the documents bucket |
| `agent/`, `lambda/` | delete (they stay in git history) |
| `tests/` | rewrite: chat and upload APIs, chunking, search and ingest with a fake database, tool loop with a fake Claude client |
| `README.md`, `docs/` | rewrite for the new design |

## Limits to design around

- API Gateway waits at most 30 seconds. The Lambda stops at 29 seconds and limits tool rounds and web searches.
  If answers need longer, the next step is a streaming Function URL.
- The Anthropic key is billed per use, outside AWS. Use a workspace with a spend limit. API throttling is set low.
- Claude Opus 5.6 costs $4 / $20 per million input / output tokens. `claude-sonnet-5-6` ($2 / $10) and
  `claude-haiku-5-5` ($0.10 / $0.50) are cheaper and faster.
- Claude Opus 5.6 requires 30-day data retention on the Anthropic organization.
- Web search is charged per search and must be allowed in the Claude Console.

## S3 documents

The stack creates one private, encrypted bucket. It is kept if the stack is deleted, so your files are not lost.

```
s3://agentic-rag-docs-<account-id>-ap-south-1/
  documents/                  only this folder is indexed
    hr/company_handbook.md
    product/user-guide.pdf
    faq/billing.txt
```

- Types read: `.md`, `.txt`, `.pdf` with selectable text (no scanned pages), up to 4 MB through the API. A file added in the S3 console can be up to 10 MB.
- The first folder under `documents/` (`hr`, `product`, `faq`) is stored as the chunk's `category`.
- Uploading or replacing a file indexes it again; deleting it removes its chunks. S3 events start the ingest Lambda.
- Run the ingest Lambda by hand with `{"reindex": true}` to rebuild everything.
- Answers cite the file, for example `s3://.../documents/hr/company_handbook.md`.

## Database design

One table, `chunks(id, source, category, chunk_no, content, embedding vector(384))`, where `source` is the S3 key, with an HNSW index for cosine distance.
Ingesting a document again replaces its chunks. A second table, `documents(source, status, error, updated_at)`,
records the state of each file.

## Database access

- The ingest Lambda signs in as the administrator, creates the table and a read-only role for the chat Lambda.
- The chat and upload Lambdas sign in as that read-only role. IAM allows each Lambda only its own database user.
- The database endpoint is reachable from the internet; TLS and IAM sign-in protect it.

## pgvector risks and costs

- **Waking up:** a paused database takes about 15 seconds to resume, and 30 seconds or more after a day paused.
  API Gateway allows 30. The Lambda answers `503 database is waking up, retry` instead of timing out.
- **Cost:** the console shows $0.18 per capacity unit per hour and $0.10 per GB-month in Mumbai. Paused, there is
  no compute charge. Running non-stop at 0.5 units would be about $66 a month.
- **Free plan:** checked on 2026-12-23. The account has $139.99 of credits, and free access ends when the credits
  or the plan period run out. Only express configuration can be selected for Aurora.
- **CDK support:** CloudFormation added express configuration in November 2026. If the installed CDK library does
  not have the property yet, set it with a property override.
- **Fallback if the deploy is refused:** a hosted Postgres with pgvector outside AWS, such as Neon, with its
  connection string in Secrets Manager.

## Phases

| # | Phase | Who | Done when |
|---|---|---|---|
| 0 | Check the account can create the Aurora cluster | done | Free plan; express configuration only |
| 1 | Write the code and tests on the branch | Claude | tests and `cdk synth` pass |
| 2 | Create the Claude API key, then run the image locally with stand-in search results, as the database does not exist yet (start Docker Desktop first) | both | a local request gets an answer (the key stays in your own terminal) |
| 3 | Create the three secrets in AWS | you | all secrets exist |
| 4 | Bootstrap CDK, create the deploy role, set `AWS_DEPLOY_ROLE_ARN` | you | stack `CREATE_COMPLETE` |
| 5 | Merge to `main` and watch the deploy | you | `test` and `deploy` are green |
| 6 | Upload a file, wait until indexed, ask about it | you | the answer cites your file; a missing token gets `401` |
| 7 | Update the guide and clean up unused resources | both | guide matches what was done |

For your phases I give one step at a time and check the result before the next.

## Later, not in this version

Scanned PDFs and Office files, conversation history in DynamoDB, streaming responses,
a stronger sign-in than a shared token.
