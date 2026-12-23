import base64
import json

import psycopg
import pytest

import agent
import aws_secrets
import chat
import upload


@pytest.fixture(autouse=True)
def fake_secrets(monkeypatch):
    monkeypatch.setenv("API_TOKEN_SECRET", "api")
    monkeypatch.setenv("ADMIN_TOKEN_SECRET", "admin")
    monkeypatch.setenv("DOCS_BUCKET", "bucket")
    monkeypatch.setattr(aws_secrets, "get", lambda env: "good")


def ask(body, token="good"):
    out = chat.handler({"headers": {"x-api-token": token}, "body": body}, None)
    return out["statusCode"], json.loads(out["body"])


def send(filename="a.md", category="hr", data=b"hello", token="good"):
    event = {
        "headers": {"x-admin-token": token},
        "requestContext": {"http": {"method": "POST"}},
        "queryStringParameters": {"filename": filename, "category": category},
        "body": base64.b64encode(data).decode(),
        "isBase64Encoded": True,
    }
    return upload.handler(event, None)["statusCode"]


def test_chat_needs_token():
    assert ask('{"message": "hi"}', token="")[0] == 401
    assert ask('{"message": "hi"}', token="bad")[0] == 401


@pytest.mark.parametrize("body", ["", "not json", "[]", '{"message": "  "}', '{"message": 5}'])
def test_chat_rejects_bad_input(body):
    assert ask(body)[0] == 400


def test_chat_answers(monkeypatch):
    monkeypatch.setattr(agent, "run", lambda q: {"answer": "three", "sources": ["s3://b/k"]})
    assert ask('{"message": "how many?"}') == (200, {"answer": "three", "sources": ["s3://b/k"]})


def test_chat_database_waking(monkeypatch):
    def sleeping(question):
        raise psycopg.OperationalError("timeout")

    monkeypatch.setattr(agent, "run", sleeping)
    assert ask('{"message": "hi"}')[0] == 503


def test_upload_writes_to_s3(monkeypatch):
    saved = {}

    class S3:
        def put_object(self, **kwargs):
            saved.update(kwargs)

    monkeypatch.setattr(upload.boto3, "client", lambda name: S3())
    assert send() == 202
    assert saved == {"Bucket": "bucket", "Key": "documents/hr/a.md", "Body": b"hello"}


def test_upload_checks():
    assert send(token="bad") == 401
    assert send(filename="../a.md") == 400
    assert send(filename="a.exe") == 400
    assert send(category="../x") == 400
    assert send(data=b"") == 400
    assert send(data=b"x" * (upload.MAX_BYTES + 1)) == 413
