"""Index documents: started by S3 when a file is added, replaced or deleted."""
import io
import logging
import os
import time
from urllib.parse import unquote_plus

import boto3
import psycopg
from pypdf import PdfReader

import db
import embeddings

log = logging.getLogger()
log.setLevel(logging.INFO)

PREFIX = "documents/"
TYPES = (".md", ".txt", ".pdf")
MAX_BYTES = 10 * 1024 * 1024
CHUNK = 1000
OVERLAP = 150

SCHEMA = [
    "SELECT pg_advisory_xact_lock(727001)",  # two uploads at once must not both create tables
    "CREATE EXTENSION IF NOT EXISTS vector",
    """CREATE TABLE IF NOT EXISTS chunks (
        id bigserial PRIMARY KEY, source text NOT NULL, category text NOT NULL,
        chunk_no int NOT NULL, content text NOT NULL, embedding vector(384) NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS chunks_source ON chunks (source)",
    "CREATE INDEX IF NOT EXISTS chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops)",
    """CREATE TABLE IF NOT EXISTS documents (
        source text PRIMARY KEY, status text NOT NULL, error text,
        updated_at timestamptz NOT NULL DEFAULT now())""",
    # rag_reader is the read-only user for the chat and upload Lambdas.
    """DO $$ BEGIN
        IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'rag_reader') THEN
            CREATE ROLE rag_reader LOGIN;
        END IF;
    END $$""",
    "GRANT rds_iam TO rag_reader",
    "GRANT USAGE ON SCHEMA public TO rag_reader",
    "GRANT SELECT ON chunks, documents TO rag_reader",
]


def connect():
    """Wait for a paused database to wake up (ingest has time, the APIs do not)."""
    for attempt in range(4):
        try:
            return db.connect(timeout=30)
        except psycopg.OperationalError:
            if attempt == 3:
                raise
            time.sleep(10)


def ensure_schema(conn):
    with conn.transaction():
        for statement in SCHEMA:
            conn.execute(statement)


def split(text):
    """Cut text into pieces of about CHUNK characters that overlap a little."""
    text = text.strip()
    pieces, start = [], 0
    while start < len(text):
        end = min(start + CHUNK, len(text))
        if end < len(text):
            # Prefer to cut at a paragraph, line or word boundary.
            for mark in ("\n\n", "\n", " "):
                cut = text.rfind(mark, start + CHUNK // 2, end)
                if cut != -1:
                    end = cut
                    break
        pieces.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - OVERLAP, start + 1)
    return [p for p in pieces if p]


def extract_text(key, data):
    if key.lower().endswith(".pdf"):
        return "\n\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
    return data.decode("utf-8", errors="replace")


def set_status(conn, source, status, error=None):
    conn.execute(
        """INSERT INTO documents (source, status, error) VALUES (%s, %s, %s)
           ON CONFLICT (source) DO UPDATE SET status = EXCLUDED.status,
           error = EXCLUDED.error, updated_at = now()""",
        (source, status, error),
    )


def remove(conn, source):
    with conn.transaction():
        conn.execute("DELETE FROM chunks WHERE source = %s", (source,))
        conn.execute("DELETE FROM documents WHERE source = %s", (source,))


def index(conn, s3, bucket, key):
    source = f"s3://{bucket}/{key}"
    parts = key.split("/")
    category = parts[1] if len(parts) > 2 else "general"
    try:
        obj = s3.get_object(Bucket=bucket, Key=key)
        if obj["ContentLength"] > MAX_BYTES:
            raise ValueError("file is larger than 10 MB")
        pieces = split(extract_text(key, obj["Body"].read()).replace("\x00", ""))
        if not pieces:
            raise ValueError("no selectable text found")
        vectors = embeddings.embed_passages(pieces)
        with conn.transaction():
            conn.execute("DELETE FROM chunks WHERE source = %s", (source,))
            with conn.cursor() as cur:
                cur.executemany(
                    "INSERT INTO chunks (source, category, chunk_no, content, embedding) "
                    "VALUES (%s, %s, %s, %s, %s::vector)",
                    [(source, category, i, p, v) for i, (p, v) in enumerate(zip(pieces, vectors))],
                )
            set_status(conn, source, "indexed")
        log.info("indexed %s (%d chunks)", source, len(pieces))
    except psycopg.OperationalError:
        raise  # let Lambda retry
    except Exception as exc:
        log.exception("failed to index %s", source)
        set_status(conn, source, "failed", str(exc)[:500])


def wanted(key):
    return key.startswith(PREFIX) and key.lower().endswith(TYPES)


def handler(event, context):
    s3 = boto3.client("s3")
    conn = connect()
    conn.autocommit = True
    try:
        ensure_schema(conn)
        if event.get("reindex"):
            bucket = os.environ["DOCS_BUCKET"]
            pages = s3.get_paginator("list_objects_v2").paginate(Bucket=bucket, Prefix=PREFIX)
            keys = [o["Key"] for page in pages for o in page.get("Contents", [])]
            for key in filter(wanted, keys):
                index(conn, s3, bucket, key)
            return {"reindexed": len(list(filter(wanted, keys)))}
        for record in event.get("Records", []):
            bucket = record["s3"]["bucket"]["name"]
            key = unquote_plus(record["s3"]["object"]["key"])
            if not wanted(key):
                continue
            if record["eventName"].startswith("ObjectRemoved"):
                remove(conn, f"s3://{bucket}/{key}")
            else:
                index(conn, s3, bucket, key)
        return {"ok": True}
    finally:
        conn.close()
