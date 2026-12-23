# Agentic RAG on AWS

Ask questions about your own documents. Claude decides what to search, using a pgvector database.

```
UPLOAD  you    -> POST /documents -> upload Lambda -> S3 -> ingest Lambda -> pgvector
QUERY   client -> POST /chat      -> chat Lambda -> pgvector + Claude -> answer with sources
```

| Folder | Contents |
|---|---|
| `app/` | one Docker image with three handlers: `chat.py`, `upload.py`, `ingest.py` |
| `infra/` | CDK stack and the GitHub deploy role |
| `tests/` | unit tests with fake AWS, database and Claude |
| `docs/` | [setup guide with screenshots](docs/SETUP.md), [design](docs/PLAN.md) |

| API | Header | Purpose |
|---|---|---|
| `POST /chat` `{"message": "..."}` | `x-api-token` | answer a question |
| `POST /documents?filename=a.pdf&category=hr` (file as body, 4 MB) | `x-admin-token` | upload a file |
| `GET /documents` | `x-admin-token` | indexing status |

The model is `claude-opus-5-6` (context `model_id` in `infra/cdk.json`), with server-side refusal fallbacks on.

Local checks:

```bash
pip install -r requirements-dev.txt -r app/requirements.txt
ruff check . && pytest -q
```
