"""Agent tools: Knowledge Base retrieval and web search."""
import contextvars
import json
import os
import urllib.request

import boto3
from strands import tool

# Sources gathered during the current request, returned to the caller.
SOURCES: contextvars.ContextVar[list] = contextvars.ContextVar("sources")


def reset_sources() -> list:
    sources: list = []
    SOURCES.set(sources)
    return sources


def _record(item: dict) -> None:
    try:
        SOURCES.get().append(item)
    except LookupError:
        pass


_kb_client = None


def _bedrock_agent_runtime():
    global _kb_client
    if _kb_client is None:
        _kb_client = boto3.client("bedrock-agent-runtime")
    return _kb_client


def retrieve_from_kb(query: str, top_k: int = 5) -> list[dict]:
    resp = _bedrock_agent_runtime().retrieve(
        knowledgeBaseId=os.environ["KNOWLEDGE_BASE_ID"],
        retrievalQuery={"text": query},
        retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": top_k}},
    )
    results = []
    for r in resp.get("retrievalResults", []):
        loc = r.get("location", {}).get("s3Location", {}).get("uri", "")
        results.append({"text": r["content"]["text"], "source": loc, "score": r.get("score")})
    return results


@tool
def search_knowledge_base(query: str) -> str:
    """Search the internal knowledge base. Use this first for any factual question.

    Args:
        query: Natural-language search query.
    """
    results = retrieve_from_kb(query)
    if not results:
        return "No relevant documents found in the knowledge base."
    for r in results:
        _record({"type": "knowledge_base", "source": r["source"], "score": r["score"]})
    return "\n\n".join(f"[{r['source']}]\n{r['text']}" for r in results)


def _tavily(query: str, api_key: str) -> list[dict]:
    req = urllib.request.Request(
        "https://api.tavily.com/search",
        data=json.dumps({"query": query, "max_results": 5}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 (fixed https URL)
        data = json.load(r)
    return [
        {"title": x["title"], "url": x["url"], "snippet": x["content"]}
        for x in data.get("results", [])
    ]


def _ddg(query: str) -> list[dict]:
    from ddgs import DDGS

    return [
        {"title": x["title"], "url": x["href"], "snippet": x["body"]}
        for x in DDGS().text(query, max_results=5)
    ]


def run_web_search(query: str) -> list[dict]:
    """Tavily if TAVILY_API_KEY is set (env), otherwise DuckDuckGo."""
    key = os.environ.get("TAVILY_API_KEY")
    return _tavily(query, key) if key else _ddg(query)


@tool
def web_search(query: str) -> str:
    """Search the public web for current or external information not in the knowledge base.

    Args:
        query: Web search query.
    """
    try:
        results = run_web_search(query)
    except Exception as exc:  # tool errors should not crash the agent
        return f"Web search failed: {exc}"
    if not results:
        return "No web results found."
    for r in results:
        _record({"type": "web", "source": r["url"], "title": r["title"]})
    return "\n\n".join(f"{r['title']} ({r['url']})\n{r['snippet']}" for r in results)
