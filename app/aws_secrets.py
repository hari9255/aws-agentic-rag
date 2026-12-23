"""Read the app's keys from one Secrets Manager secret, cached for 5 minutes.

The secret holds key/value pairs: the Anthropic API key, the client token and the admin token.
Keys are recognised by name, ignoring case and punctuation, so `anthropic-api-key`,
`ANTHROPIC_API_KEY` and `agentic-rag/anthropic-api-key` all work.
"""
import hmac
import json
import os
import re
import time

import boto3

TTL = 300
_cache = {}

MATCHES = {
    "anthropic": lambda k: "anthropic" in k,
    "api": lambda k: "token" in k and "admin" not in k and "anthropic" not in k,
    "admin": lambda k: "admin" in k,
}


def _load():
    name = os.environ["SECRET_NAME"]
    cached = _cache.get(name)
    if cached and time.monotonic() - cached[0] < TTL:
        return cached[1]
    client = boto3.client("secretsmanager")
    raw = client.get_secret_value(SecretId=name)["SecretString"]
    try:
        values = {re.sub(r"[^a-z0-9]", "", k.lower()): str(v).strip()
                  for k, v in json.loads(raw).items()}
    except (ValueError, AttributeError):
        # Never include the content in the message: it holds the keys.
        raise RuntimeError(f"secret {name} must be stored as key/value pairs") from None
    _cache[name] = (time.monotonic(), values)
    return values


def get(kind):
    """Return the value for kind: "anthropic", "api" or "admin"."""
    values = _load()
    found = [k for k in values if MATCHES[kind](k)]
    if len(found) != 1 or not values[found[0]]:
        raise RuntimeError(f"no single key for '{kind}' in the secret; keys present: {list(values)}")
    return values[found[0]]


def token_matches(sent, kind):
    if not sent:
        return False
    return hmac.compare_digest(sent.encode(), get(kind).encode())
