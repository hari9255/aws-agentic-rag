"""POST /documents uploads one file to S3. GET /documents lists indexing status."""
import logging
import os
import re

import boto3
import psycopg

import aws_secrets
import db
from common import body_bytes, header, response

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_BYTES = 4 * 1024 * 1024
CATEGORY = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")
FILENAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,120}\.(md|txt|pdf)", re.IGNORECASE)


def upload(event):
    params = event.get("queryStringParameters") or {}
    filename = params.get("filename", "")
    category = params.get("category", "")
    if not CATEGORY.fullmatch(category):
        return response(400, {"error": "category: lower-case letters, digits, - or _"})
    if not FILENAME.fullmatch(filename):
        return response(400, {"error": "filename: a plain name ending in .md, .txt or .pdf"})
    data = body_bytes(event)
    if not data:
        return response(400, {"error": "Send the file as the request body"})
    if len(data) > MAX_BYTES:
        return response(413, {"error": "File is larger than 4 MB"})
    key = f"documents/{category}/{filename}"
    boto3.client("s3").put_object(Bucket=os.environ["DOCS_BUCKET"], Key=key, Body=data)
    return response(202, {"key": key, "status": "uploaded, indexing starts now"})


def list_documents():
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT source, status, error, updated_at FROM documents ORDER BY source"
        ).fetchall()
    return response(200, {"documents": [
        {"key": s, "status": st, "error": e, "updated_at": u.isoformat()} for s, st, e, u in rows
    ]})


def handler(event, context):
    try:
        if not aws_secrets.token_matches(header(event, "x-admin-token"), "ADMIN_TOKEN_SECRET"):
            return response(401, {"error": "Missing or wrong x-admin-token"})
        if event["requestContext"]["http"]["method"] == "POST":
            return upload(event)
        return list_documents()
    except psycopg.OperationalError:
        log.exception("database not reachable")
        return response(503, {"error": "Database is waking up, retry in a few seconds"})
    except psycopg.errors.UndefinedTable:
        return response(200, {"documents": []})
    except Exception:
        log.exception("documents request failed")
        return response(500, {"error": "Internal error, see the Lambda logs"})
