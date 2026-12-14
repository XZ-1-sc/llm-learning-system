import logging
from uuid import UUID

import psycopg

from backend.database import get_connection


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
