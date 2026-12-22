"""AgentCore Memory helpers: short-term events + long-term semantic/preference records."""
import logging
import os

from bedrock_agentcore.memory import MemoryClient

log = logging.getLogger(__name__)
_client = None


def _mem() -> MemoryClient:
    global _client
    if _client is None:
        _client = MemoryClient(region_name=os.environ.get("AWS_REGION"))
    return _client


def fetch_long_term(actor_id: str, query: str, top_k: int = 5) -> list[str]:
    """Return long-term memory snippets for this user relevant to the query."""
    memory_id = os.environ.get("MEMORY_ID")
    if not memory_id:
        return []
    snippets: list[str] = []
    for ns in (f"/users/{actor_id}/facts", f"/users/{actor_id}/preferences"):
        try:
            records = _mem().retrieve_memories(
                memory_id=memory_id, namespace=ns, query=query, top_k=top_k
            )
        except Exception:
            log.exception("Memory retrieval failed for %s", ns)
            continue
        for r in records or []:
            text = r.get("content", {}).get("text")
            if text:
                snippets.append(text)
    return snippets


def fetch_recent_turns(actor_id: str, session_id: str, k: int = 6) -> list[dict]:
    """Short-term memory: last k conversation turns of this session."""
    memory_id = os.environ.get("MEMORY_ID")
    if not memory_id:
        return []
    try:
        turns = _mem().get_last_k_turns(
            memory_id=memory_id, actor_id=actor_id, session_id=session_id, k=k
        )
    except Exception:
        log.exception("Short-term memory fetch failed")
        return []
    return [m for turn in turns for m in turn]


def save_turn(actor_id: str, session_id: str, user_text: str, assistant_text: str) -> None:
    memory_id = os.environ.get("MEMORY_ID")
    if not memory_id:
        return
    try:
        _mem().create_event(
            memory_id=memory_id,
            actor_id=actor_id,
            session_id=session_id,
            messages=[(user_text, "USER"), (assistant_text, "ASSISTANT")],
        )
    except Exception:
        log.exception("Failed to save memory event")
