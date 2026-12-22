import io
import json

import pytest
from botocore.exceptions import ClientError

import handler


class FakeClient:
    def __init__(self, body=None, error=None):
        self.body, self.error, self.calls = body, error, []

    def invoke_agent_runtime(self, **kw):
        self.calls.append(kw)
        if self.error:
            raise self.error
        return {"response": io.BytesIO(self.body)}


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("AGENT_RUNTIME_ARN", "arn:aws:bedrock-agentcore:us-east-1:1:runtime/x")


def event(body):
    return {"body": json.dumps(body)}


def use(monkeypatch, client):
    monkeypatch.setattr(handler, "_agentcore", lambda: client)


def test_success(monkeypatch):
    c = FakeClient(json.dumps({"answer": "hi", "sources": [{"source": "s3://x"}]}).encode())
    use(monkeypatch, c)
    r = handler.lambda_handler(event({"message": "hello", "user_id": "u1"}), None)
    body = json.loads(r["body"])
    assert r["statusCode"] == 200 and body["answer"] == "hi"
    assert len(body["session_id"]) >= 33
    sent = json.loads(c.calls[0]["payload"])
    assert sent == {"prompt": "hello", "actor_id": "u1"}


def test_plain_text_response(monkeypatch):
    use(monkeypatch, FakeClient(b"plain"))
    r = handler.lambda_handler(event({"message": "x"}), None)
    assert json.loads(r["body"])["answer"] == "plain"


@pytest.mark.parametrize("body", [{}, {"message": "  "}, {"message": 5},
                                  {"message": "a", "session_id": "short"}])
def test_validation(body):
    assert handler.lambda_handler(event(body), None)["statusCode"] == 400


def test_bad_json():
    assert handler.lambda_handler({"body": "{nope"}, None)["statusCode"] == 400


def test_throttle(monkeypatch):
    err = ClientError({"Error": {"Code": "ThrottlingException"}}, "InvokeAgentRuntime")
    use(monkeypatch, FakeClient(error=err))
    assert handler.lambda_handler(event({"message": "x"}), None)["statusCode"] == 429


def test_agent_not_deployed(monkeypatch):
    monkeypatch.delenv("AGENT_RUNTIME_ARN")
    r = handler.lambda_handler(event({"message": "x"}), None)
    assert r["statusCode"] == 503
