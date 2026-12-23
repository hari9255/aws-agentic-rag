"""Turn text into 384-number vectors with a small model that runs inside the container."""
import os

MODEL_NAME = "BAAI/bge-small-en-v1.5"
_model = None


def _get_model():
    global _model
    if _model is None:
        from fastembed import TextEmbedding

        _model = TextEmbedding(MODEL_NAME, cache_dir=os.environ.get("FASTEMBED_CACHE"))
    return _model


def to_pgvector(vector):
    return "[" + ",".join(f"{float(x):.7f}" for x in vector) + "]"


def embed_passages(texts):
    return [to_pgvector(v) for v in _get_model().passage_embed(texts)]


def embed_query(text):
    return to_pgvector(next(iter(_get_model().query_embed(text))))
