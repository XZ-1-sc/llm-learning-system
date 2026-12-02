from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Literal

from backend.vector_store import EMBEDDING_DIMENSIONS


EMBEDDING_MODEL = "intfloat/multilingual-e5-small"
EMBEDDING_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
EMBEDDING_MODEL_KEY = f"{EMBEDDING_MODEL}@{EMBEDDING_REVISION}"


@lru_cache(maxsize=1)
def _load_model():
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(
        EMBEDDING_MODEL,
        revision=EMBEDDING_REVISION,
        device="cpu",
        cache_folder=str(Path(__file__).resolve().parents[1] / "tmp" / "embeddings"),
        token=False,
        trust_remote_code=False,
        model_kwargs={"use_safetensors": True},
    )


def embed_texts(texts: Sequence[str], kind: Literal["query", "passage"]) -> list[list[float]]:
    if not texts:
        return []

    embeddings = _load_model().encode(
        [f"{kind}: {text}" for text in texts],
        normalize_embeddings=True,
        show_progress_bar=False,
    ).tolist()
    if any(len(embedding) != EMBEDDING_DIMENSIONS for embedding in embeddings):
        raise ValueError(f"嵌入模型必须生成 {EMBEDDING_DIMENSIONS} 维向量")
    return embeddings
