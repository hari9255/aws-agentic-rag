"""API Gateway (HTTP API) -> Lambda -> Bedrock AgentCore Runtime.

Request  (POST /chat):  {"message": str, "session_id"?: str, "user_id"?: str}
Response (200):         {"answer": str, "sources": list, "session_id": str, "user_id": str}
"""
import base64
import json
import logging
import os
import uuid

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

logger = logging.getLogger()
logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))

MAX_MESSAGE_CHARS = 8000
_client = None


def _agentcore():
    global _client
    if _client is None:
        _client = boto3.client(
            "bedrock-agentcore",
            region_name=os.environ.get("AWS_REGION"),
            config=Config(read_timeout=115, retries={"max_attempts": 2}),
        )
    return _client


def _resp(status: int, body: dict) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(body),
    }


def _parse_body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("body must be a JSON object")
    return data


def _read_agent_response(response: dict) -> dict:
    stream = response["response"]
    text = stream.read().decode("utf-8") if hasattr(stream, "read") else "".join(
        chunk.decode("utf-8") for chunk in stream
    )
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return {"answer": text, "sources": []}
    if isinstance(parsed, dict):
        return {"answer": parsed.get("answer", ""), "sources": parsed.get("sources", [])}
    return {"answer": str(parsed), "sources": []}


def lambda_handler(event, context):
    try:
        data = _parse_body(event)
    except (ValueError, UnicodeDecodeError):
        return _resp(400, {"error": "Body must be a valid JSON object"})

    message = data.get("message")
    if not isinstance(message, str) or not message.strip():
        return _resp(400, {"error": "'message' is required"})
    if len(message) > MAX_MESSAGE_CHARS:
        return _resp(400, {"error": f"'message' exceeds {MAX_MESSAGE_CHARS} characters"})

    # AgentCore requires runtimeSessionId of at least 33 characters.
    session_id = data.get("session_id") or f"session-{uuid.uuid4()}"
    if not isinstance(session_id, str) or not 33 <= len(session_id) <= 256:
        return _resp(400, {"error": "'session_id' must be a string of 33-256 characters"})
    user_id = str(data.get("user_id") or "anonymous")[:128]

    runtime_arn = os.environ.get("AGENT_RUNTIME_ARN")
    if not runtime_arn:
        return _resp(503, {"error": "Agent is not deployed yet"})

    payload = {"prompt": message.strip(), "actor_id": user_id}
    try:
        response = _agentcore().invoke_agent_runtime(
            agentRuntimeArn=runtime_arn,
            runtimeSessionId=session_id,
            contentType="application/json",
            accept="application/json",
            payload=json.dumps(payload).encode("utf-8"),
        )
        result = _read_agent_response(response)
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code", "")
        logger.exception("AgentCore invocation failed: %s", code)
        if code == "ThrottlingException":
            return _resp(429, {"error": "Agent is busy, retry shortly"})
        if code in ("ValidationException", "ResourceNotFoundException"):
            return _resp(502, {"error": "Agent configuration error"})
        return _resp(502, {"error": "Agent invocation failed"})
    except Exception:
        logger.exception("Unexpected error")
        return _resp(500, {"error": "Internal error"})

    return _resp(200, {**result, "session_id": session_id, "user_id": user_id})
