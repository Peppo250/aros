from app.llm.client import embed_texts


def embed(text: str) -> list[float]:
    """Embed one text with the configured embedding model (AROS_EMBEDDINGS)."""
    return embed_texts([text])[0]
