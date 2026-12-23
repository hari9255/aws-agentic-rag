"""Read secrets from AWS Secrets Manager, cached for 5 minutes."""
import hmac
import os
import time

import boto3

TTL = 300
_cache = {}


def get(env_name):
    """Return the value of the secret whose name is in the environment variable `env_name`."""
    name = os.environ[env_name]
    cached = _cache.get(name)
    if cached and time.monotonic() - cached[0] < TTL:
        return cached[1]
    client = boto3.client("secretsmanager")
    value = client.get_secret_value(SecretId=name)["SecretString"].strip()
    _cache[name] = (time.monotonic(), value)
    return value


def token_matches(sent, env_name):
    if not sent:
        return False
    return hmac.compare_digest(sent.encode(), get(env_name).encode())
