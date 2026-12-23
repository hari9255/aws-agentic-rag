from contextlib import nullcontext
from io import BytesIO
from types import SimpleNamespace as NS

import pytest

import agent
import ingest


class FakeClaude:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self.replies.pop(0)


def tool_call():
    block = NS(type="tool_use", id="t1", input={"query": "remote work"})
    return NS(stop_reason="tool_use", content=[block])


def text(value):
    return NS(stop_reason="end_turn", content=[NS(type="text", text=value)])


def search(query):
    return [{"source": "s3://b/documents/hr/h.md", "category": "hr", "content": "3 days"}]


def test_agent_searches_then_answers():
    claude = FakeClaude([tool_call(), text("3 days")])
    out = agent.run("how many?", client=claude, search_fn=search)
    assert out == {"answer": "3 days", "sources": ["s3://b/documents/hr/h.md"]}
    result = claude.calls[1]["messages"][-1]["content"][0]
    assert result["tool_use_id"] == "t1" and "3 days" in result["content"]


def test_agent_stops_offering_tools_after_max_rounds():
    claude = FakeClaude([tool_call()] * agent.MAX_ROUNDS + [text("done")])
    agent.run("q", client=claude, search_fn=search)
    assert claude.calls[-1]["tool_choice"] == {"type": "none"}


def test_agent_refusal():
    claude = FakeClaude([NS(stop_reason="refusal", content=[])])
    with pytest.raises(agent.AgentRefused):
        agent.run("q", client=claude, search_fn=search)


def test_split_overlaps_and_covers_everything():
    words = " ".join(f"word{i}" for i in range(600))
    pieces = ingest.split(words)
    assert len(pieces) > 3 and all(len(p) <= ingest.CHUNK for p in pieces)
    assert pieces[0].startswith("word0") and pieces[-1].endswith("word599")
    assert ingest.split("   ") == []


class FakeDb:
    def __init__(self):
        self.statements = []

    def transaction(self):
        return nullcontext()

    def cursor(self):
        return nullcontext(NS(executemany=lambda sql, rows: self.statements.append((sql, rows))))

    def execute(self, sql, params=None):
        self.statements.append((sql, params))


def s3_with(data):
    return NS(get_object=lambda **kw: {"ContentLength": len(data), "Body": BytesIO(data)})


def test_index_stores_chunks_and_category(monkeypatch):
    monkeypatch.setattr(ingest.embeddings, "embed_passages", lambda p: ["[0]"] * len(p))
    conn = FakeDb()
    ingest.index(conn, s3_with(b"Remote work: 3 days."), "b", "documents/hr/h.md")
    rows = next(p for s, p in conn.statements if s.startswith("INSERT INTO chunks"))
    assert rows[0][:3] == ("s3://b/documents/hr/h.md", "hr", 0)
    assert conn.statements[-1][1][1] == "indexed"


def test_index_records_failure():
    conn = FakeDb()
    ingest.index(conn, s3_with(b""), "b", "documents/hr/empty.txt")
    assert conn.statements[-1][1][1:] == ("failed", "no selectable text found")
