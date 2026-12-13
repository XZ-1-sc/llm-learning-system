from uuid import UUID

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.database import get_connection
from backend.schemas import RagTrace, RagTraceRead


def save_trace(trace: RagTrace, user_id: UUID) -> None:
    with get_connection() as connection:
        connection.execute("SET LOCAL statement_timeout = '2s'")
        connection.execute(
            """
            INSERT INTO rag_traces (
                trace_id, user_id, passage_id, cosine_distance, evidence_sufficient,
                model_calls, stage_ms, total_ms, outcome, failed_stage
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            ON CONFLICT (trace_id) DO NOTHING
            """,
            (
                trace.trace_id, user_id, trace.passage_id, trace.cosine_distance, trace.evidence_sufficient,
                trace.model_calls, Jsonb(trace.stage_ms), trace.total_ms, trace.outcome, trace.failed_stage,
            ),
        )


def get_trace(trace_id: UUID, user_id: UUID) -> RagTraceRead | None:
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT trace_id, passage_id, cosine_distance, evidence_sufficient,
                       model_calls, stage_ms, total_ms, outcome, failed_stage, created_at
                FROM rag_traces
                WHERE trace_id = %s AND user_id = %s
                """,
                (trace_id, user_id),
            )
            row = cursor.fetchone()

    if row is None:
        return None
    row["trace_id"] = row["trace_id"].hex
    return RagTraceRead.model_validate(row)
