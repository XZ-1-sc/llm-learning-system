import logging
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from time import perf_counter
from uuid import UUID

import psycopg

from backend.database import get_connection
from backend.embeddings import EMBEDDING_MODEL_KEY, embed_texts
from backend.knowledge import KNOWLEDGE_PASSAGES
from backend.rag_answer import answer_from_context, judge_evidence
from backend.schemas import KnowledgePassageRead, RagCitation, RagContextRead, RagTrace, VerifiedRagAnswerRead
from backend.trace_store import save_trace
from backend.vector_store import find_nearest_passages


class RagRetrievalError(Exception):
    pass


@contextmanager
def measure_stage(trace: RagTrace, stage: str) -> Iterator[None]:
    started = perf_counter()
    try:
        yield
    except Exception:
        trace.failed_stage = stage
        raise
    finally:
        trace.stage_ms[stage] = round((perf_counter() - started) * 1000, 3)


def retrieve_candidate(question: str, trace: RagTrace) -> KnowledgePassageRead:
    try:
        with measure_stage(trace, "embedding"):
            vector = embed_texts([question], "query")[0]
        with measure_stage(trace, "retrieval"):
            with get_connection() as connection:
                nearest = find_nearest_passages(connection, EMBEDDING_MODEL_KEY, vector, limit=1)
            if nearest:
                passage_id, distance = nearest[0]
                for passage in KNOWLEDGE_PASSAGES:
                    if passage.id == passage_id:
                        trace.passage_id = passage.id
                        trace.cosine_distance = distance
                        return passage
            raise RagRetrievalError
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, psycopg.Error) as error:
        raise RagRetrievalError from error


def answer_with_verification(question: str, user_id: UUID, trace: RagTrace | None = None) -> VerifiedRagAnswerRead:
    trace = trace or RagTrace()
    started = perf_counter()
    try:
        passage = retrieve_candidate(question, trace)
        with measure_stage(trace, "verification"):
            verdict = judge_evidence(question, passage.text, user_id=user_id, trace=trace)
            trace.evidence_sufficient = verdict.sufficient
        evidence = RagContextRead(
            status="ready" if verdict.sufficient else "insufficient_evidence",
            question=question,
            context=f"[{passage.id}]\n{verdict.quote}" if verdict.sufficient else "",
            citations=[RagCitation(passage_id=passage.id, source=passage.source)] if verdict.sufficient else [],
        )
        with measure_stage(trace, "generation") if verdict.sufficient else nullcontext():
            result = answer_from_context(evidence, user_id=user_id, trace=trace)
        trace.outcome = result.status
    finally:
        trace.total_ms = round((perf_counter() - started) * 1000, 3)
        logger = logging.getLogger("uvicorn.error")
        logger.info("rag_trace %s", trace.model_dump_json())
        try:
            save_trace(trace, user_id)
        except (psycopg.Error, OSError, KeyError, ValueError) as error:
            logger.warning("rag_trace_save_failed trace_id=%s error=%s", trace.trace_id, type(error).__name__)
    return VerifiedRagAnswerRead(
        **result.model_dump(),
        evidence_quote=verdict.quote if result.status == "answered" else None,
        trace=trace,
    )
