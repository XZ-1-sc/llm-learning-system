from uuid import UUID

import psycopg

from backend.database import get_connection


MODEL_CALL_LIMIT = 10


class ModelRateLimited(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after


class ModelLimitUnavailable(Exception):
    pass


def reserve_model_call(user_id: UUID) -> None:
    try:
        with get_connection() as connection:
            calls, remaining = connection.execute(
                """
                INSERT INTO model_rate_limits AS limits (user_id, calls, reset_at)
                VALUES (%s, 1, CURRENT_TIMESTAMP + INTERVAL '60 seconds')
                ON CONFLICT (user_id) DO UPDATE SET
                    calls = CASE WHEN limits.reset_at <= CURRENT_TIMESTAMP THEN 1 ELSE limits.calls + 1 END,
                    reset_at = CASE WHEN limits.reset_at <= CURRENT_TIMESTAMP THEN EXCLUDED.reset_at ELSE limits.reset_at END
                RETURNING calls, CEIL(EXTRACT(EPOCH FROM reset_at - CURRENT_TIMESTAMP))::integer
                """,
                (user_id,),
            ).fetchone()
            if calls > MODEL_CALL_LIMIT:
                raise ModelRateLimited(remaining)
    except (psycopg.Error, OSError, KeyError) as error:
        raise ModelLimitUnavailable from error
