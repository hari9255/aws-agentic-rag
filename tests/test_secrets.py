import json

import pytest

import aws_secrets


def store(monkeypatch, content):
    class Client:
        def get_secret_value(self, SecretId):
            return {"SecretString": content}

    aws_secrets._cache.clear()
    monkeypatch.setenv("SECRET_NAME", "s")
    monkeypatch.setattr(aws_secrets.boto3, "client", lambda name: Client())


@pytest.mark.parametrize("names", [
    ("agentic-rag/anthropic-api-key", "agentic-rag/api-token", "agentic-rag/admin-token"),
    ("ANTHROPIC_API_KEY", "API_TOKEN", "ADMIN_TOKEN"),
])
def test_keys_are_found_by_name(monkeypatch, names):
    store(monkeypatch, json.dumps(dict(zip(names, ["a", "b", "c"]))))
    assert [aws_secrets.get(k) for k in ("anthropic", "api", "admin")] == ["a", "b", "c"]


def test_errors_never_contain_values(monkeypatch):
    for content in ('{"other": "TOPSECRET"}', "TOPSECRET"):
        store(monkeypatch, content)
        with pytest.raises(RuntimeError) as error:
            aws_secrets.get("admin")
        assert "TOPSECRET" not in str(error.value)
