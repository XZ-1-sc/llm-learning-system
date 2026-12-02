from backend.database import get_connection
from backend.embeddings import EMBEDDING_MODEL_KEY, embed_texts
from backend.knowledge import KNOWLEDGE_PASSAGES
from backend.vector_store import save_passage_embeddings


def main() -> None:
    texts = [f"{passage.source.title}\n{passage.text}" for passage in KNOWLEDGE_PASSAGES]
    vectors = embed_texts(texts, "passage")
    embeddings = dict(zip((passage.id for passage in KNOWLEDGE_PASSAGES), vectors, strict=True))
    with get_connection() as connection:
        save_passage_embeddings(connection, EMBEDDING_MODEL_KEY, embeddings)
    print(f"已写入 {len(embeddings)} 个知识片段向量（{EMBEDDING_MODEL_KEY}）")


if __name__ == "__main__":
    main()
