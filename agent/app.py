"""AgentCore Runtime entrypoint: Strands agent with KB + web search + memory."""
import os
import re

from bedrock_agentcore.runtime import BedrockAgentCoreApp
from strands import Agent
from strands.models import BedrockModel

import memory
from tools import reset_sources, search_knowledge_base, web_search

MODEL_ID = os.environ.get("MODEL_ID", "global.anthropic.claude-sonnet-4-5-20250929-v1:0")

SYSTEM_PROMPT = """You are a helpful research assistant.
1. For factual questions, call search_knowledge_base first.
2. If the knowledge base lacks the answer, or the question needs current/public info, call web_search.
3. Answer using only retrieved information; say so if you cannot find it.
4. Cite sources (document path or URL) inline.
5. Use the provided user memory to personalise answers; never invent memories."""

app = BedrockAgentCoreApp()
_model = BedrockModel(model_id=MODEL_ID)


def _safe_actor(actor_id: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_.-]", "_", actor_id or "anonymous")[:128]


@app.entrypoint
def invoke(payload, context):
    prompt = (payload or {}).get("prompt", "").strip()
    if not prompt:
        return {"answer": "No prompt provided.", "sources": []}
    actor_id = _safe_actor(payload.get("actor_id"))
    session_id = getattr(context, "session_id", None) or "default-session"

    long_term = memory.fetch_long_term(actor_id, prompt)
    recent = memory.fetch_recent_turns(actor_id, session_id)

    system = SYSTEM_PROMPT
    if long_term:
        system += "\n\nKnown about this user:\n- " + "\n- ".join(long_term)

    messages = [
        {"role": m["role"].lower(), "content": [{"text": m["content"]["text"]}]}
        for m in recent
        if m.get("role", "").upper() in ("USER", "ASSISTANT")
    ]

    sources = reset_sources()
    agent = Agent(
        model=_model,
        system_prompt=system,
        tools=[search_knowledge_base, web_search],
        messages=messages,
        callback_handler=None,
    )
    answer = str(agent(prompt))
    memory.save_turn(actor_id, session_id, prompt, answer)
    return {"answer": answer, "sources": sources}


if __name__ == "__main__":
    app.run()
