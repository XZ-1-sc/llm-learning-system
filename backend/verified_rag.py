import psycopg

from backend.database import get_connection
from backend.embeddings import EMBEDDING_MODEL_KEY, embed_texts
from backend.knowledge import KNOWLEDGE_PASSAGES
from backend.rag_answer import answer_from_context, judge_evidence
from backend.schemas import KnowledgePassageRead, RagCitation, RagContextRead, VerifiedRagAnswerRead
from backend.vector_store import find_nearest_passages


class RagRetrievalError(Exception):
    pass


def retrieve_candidate(question: str) -> KnowledgePassageRead:
    try:
        vector = embed_texts([question], "query")[0]
        with get_connection() as connection:
            nearest = find_nearest_passages(connection, EMBEDDING_MODEL_KEY, vector, limit=1)
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, psycopg.Error) as error:
        raise RagRetrievalError from error

    if nearest:
        for passage in KNOWLEDGE_PASSAGES:
            if passage.id == nearest[0][0]:
                return passage
    raise RagRetrievalError


def answer_with_verification(question: str) -> VerifiedRagAnswerRead:
    passage = retrieve_candidate(question)
    verdict = judge_evidence(question, passage.text)
    evidence = RagContextRead(
        status="ready" if verdict.sufficient else "insufficient_evidence",
        question=question,
        context=f"[{passage.id}]\n{verdict.quote}" if verdict.sufficient else "",
        citations=[RagCitation(passage_id=passage.id, source=passage.source)] if verdict.sufficient else [],
    )
    result = answer_from_context(evidence)
    return VerifiedRagAnswerRead(
        **result.model_dump(),
        evidence_quote=verdict.quote if result.status == "answered" else None,
    )
