from psycopg.types.json import Jsonb

from backend.database import get_connection
from backend.schemas import RagTrace


def save_trace(trace: RagTrace) -> None:
    with get_connection() as connection:
        connection.execute("SET LOCAL statement_timeout = '2s'")
        connection.execute(
            """
            INSERT INTO rag_traces (
                trace_id, passage_id, cosine_distance, evidence_sufficient,
                model_calls, stage_ms, total_ms, outcome, failed_stage
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (trace_id) DO NOTHING
            """,
            (
                trace.trace_id, trace.passage_id, trace.cosine_distance, trace.evidence_sufficient,
                trace.model_calls, Jsonb(trace.stage_ms), trace.total_ms, trace.outcome, trace.failed_stage,
            ),
        )
