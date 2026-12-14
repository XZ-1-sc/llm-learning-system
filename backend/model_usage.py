import logging
from uuid import UUID

import psycopg
from psycopg.rows import dict_row

from backend.database import get_connection
from backend.schemas import ModelUsageGroupRead, ModelUsageRead


def token_counts(usage: object) -> tuple[int, int] | tuple[None, None]:
    if not isinstance(usage, dict):
        return None, None
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    if not all(type(count) is int and 0 <= count <= 2_147_483_647 for count in (prompt, completion)):
        return None, None
    total = usage.get("total_tokens", prompt + completion)
    if type(total) is not int or total != prompt + completion:
        return None, None
    return prompt, completion


def save_model_usage(user_id: UUID, model: str, stage: str, trace_id: str | None, usage: object) -> None:
    prompt, completion = token_counts(usage)
    try:
        with get_connection() as connection:
            connection.execute("SET LOCAL statement_timeout = '2s'")
            connection.execute(
                """
                INSERT INTO model_token_usage
                    (user_id, model, stage, trace_id, prompt_tokens, completion_tokens)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (user_id, model, stage, trace_id, prompt, completion),
            )
    except (psycopg.Error, OSError, KeyError, ValueError) as error:
        logging.getLogger("uvicorn.error").warning(
            "model_usage_save_failed trace_id=%s stage=%s error=%s", trace_id, stage, type(error).__name__
        )


def get_model_usage(user_id: UUID) -> ModelUsageRead:
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT COUNT(*) AS model_calls,
                       COUNT(*) - COUNT(total_tokens) AS unknown_calls,
                       CASE WHEN COUNT(*) = 0 THEN 0 ELSE SUM(prompt_tokens) END AS prompt_tokens,
                       CASE WHEN COUNT(*) = 0 THEN 0 ELSE SUM(completion_tokens) END AS completion_tokens,
                       CASE WHEN COUNT(*) = 0 THEN 0 ELSE SUM(total_tokens) END AS total_tokens
                FROM model_token_usage
                WHERE user_id = %s
                """,
                (user_id,),
            )
            return ModelUsageRead.model_validate(cursor.fetchone())


def get_model_usage_breakdown(user_id: UUID) -> list[ModelUsageGroupRead]:
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT model, stage, COUNT(*) AS model_calls,
                       COUNT(*) - COUNT(total_tokens) AS unknown_calls,
                       SUM(prompt_tokens) AS prompt_tokens,
                       SUM(completion_tokens) AS completion_tokens,
                       SUM(total_tokens) AS total_tokens
                FROM model_token_usage
                WHERE user_id = %s
                GROUP BY model, stage
                ORDER BY model, CASE WHEN stage = 'verification' THEN 0 ELSE 1 END
                """,
                (user_id,),
            )
            return [ModelUsageGroupRead.model_validate(row) for row in cursor]
