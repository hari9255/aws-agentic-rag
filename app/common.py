"""HTTP helpers shared by the API Lambdas."""
import base64
import json


def response(status, body):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json"},
        "body": json.dumps(body),
    }


def header(event, name):
    # HTTP API sends header names in lower case.
    return (event.get("headers") or {}).get(name, "")


def body_bytes(event):
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        return base64.b64decode(body)
    return body.encode("utf-8")
