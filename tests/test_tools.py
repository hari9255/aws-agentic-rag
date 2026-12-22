import types
import sys

# Stub strands.tool so tests don't need the strands package.
strands = types.ModuleType("strands")
strands.tool = lambda f: f
sys.modules.setdefault("strands", strands)

import tools  # noqa: E402


class FakeKB:
    def retrieve(self, **kw):
        assert kw["knowledgeBaseId"] == "KB1"
        return {"retrievalResults": [{
            "content": {"text": "Remote 3 days"}, "score": 0.9,
            "location": {"s3Location": {"uri": "s3://b/handbook.md"}}}]}


def test_kb_search_records_sources(monkeypatch):
    monkeypatch.setenv("KNOWLEDGE_BASE_ID", "KB1")
    monkeypatch.setattr(tools, "_bedrock_agent_runtime", lambda: FakeKB())
    sources = tools.reset_sources()
    out = tools.search_knowledge_base("remote policy")
    assert "Remote 3 days" in out
    assert sources[0]["source"] == "s3://b/handbook.md"


def test_web_search(monkeypatch):
    monkeypatch.setattr(tools, "run_web_search",
                        lambda q: [{"title": "T", "url": "http://u", "snippet": "S"}])
    sources = tools.reset_sources()
    assert "http://u" in tools.web_search("q")
    assert sources[0]["type"] == "web"


def test_web_search_failure(monkeypatch):
    def boom(q):
        raise RuntimeError("down")
    monkeypatch.setattr(tools, "run_web_search", boom)
    assert "failed" in tools.web_search("q")
