"""Find the document chunks closest to a query."""
import db
import embeddings

SQL = """
SELECT source, category, content
FROM chunks
ORDER BY embedding <=> %s::vector
LIMIT %s
"""


def search(query, limit=5):
    vector = embeddings.embed_query(query)
    with db.connect() as conn:
        rows = conn.execute(SQL, (vector, limit)).fetchall()
    return [{"source": s, "category": c, "content": t} for s, c, t in rows]
