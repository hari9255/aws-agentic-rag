"""POST /chat: a client asks a question."""
import json
import logging

import anthropic
import psycopg

import agent
import aws_secrets
from common import body_bytes, header, response

log = logging.getLogger()
log.setLevel(logging.INFO)

MAX_MESSAGE = 4000


def handler(event, context):
    try:
        if not aws_secrets.token_matches(header(event, "x-api-token"), "API_TOKEN_SECRET"):
            return response(401, {"error": "Missing or wrong x-api-token"})

        try:
            message = json.loads(body_bytes(event))["message"].strip()
        except (ValueError, KeyError, TypeError, AttributeError):
            return response(400, {"error": 'Send JSON like {"message": "your question"}'})
        if not message or len(message) > MAX_MESSAGE:
            return response(400, {"error": f"message must be 1 to {MAX_MESSAGE} characters"})

        return response(200, agent.run(message))
    except psycopg.OperationalError:
        log.exception("database not reachable")
        return response(503, {"error": "Database is waking up, retry in a few seconds"})
    except (agent.AgentTimeout, anthropic.APITimeoutError):
        return response(504, {"error": "Ran out of time, try a simpler question"})
    except agent.AgentRefused:
        return response(502, {"error": "Claude declined to answer this"})
    except anthropic.RateLimitError:
        return response(429, {"error": "Rate limited, retry shortly"})
    except anthropic.APIError:
        log.exception("Claude API call failed")
        return response(502, {"error": "Claude API call failed"})
    except Exception:
        log.exception("chat failed")
        return response(500, {"error": "Internal error, see the Lambda logs"})
