from uuid import UUID

import psycopg
from fastapi import FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from backend.auth import CurrentUser, router as auth_router
from backend.schemas import LearnerProfileCreate, LearnerProfileRead
from psycopg.rows import dict_row
from backend.database import get_connection
from backend.diagnostics import QUESTIONS
from backend.diagnostics import QUESTIONS, grade_diagnostic, recommend_study, recommend_study_tasks
from backend.knowledge import build_rag_context, find_knowledge_passages
from backend.learning_resources import LEARNING_RESOURCES, find_learning_resources
from backend.model_limits import ModelLimitUnavailable, ModelRateLimited
from backend.model_usage import get_model_usage, get_model_usage_breakdown
from backend.rag_answer import RagModelNotConfiguredError, RagModelResponseError, answer_from_knowledge
from backend.trace_store import get_trace
from backend.verified_rag import RagRetrievalError, answer_with_verification
from backend.schemas import (
    DiagnosticResultRead,
    DiagnosticSubmission,
    KnowledgePassageRead,
    LearningPlanRead,
    LearningPlanStep,
    LearningResourceRead,
    LearningTopic,
    LearnerProfileCreate,
    LearnerProfileRead,
    ModelUsageGroupRead,
    ModelUsageRead,
    RagAnswerRead,
    RagContextRead,
    RagContextRequest,
    RagQuestion,
    RagTrace,
    RagTraceRead,
    VerifiedRagAnswerRead,
)

app = FastAPI(title="RAG个性化学习系统")
app.include_router(auth_router)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, error: RequestValidationError):
    if request.url.path.startswith("/auth/"):
        return JSONResponse(status_code=422, content={"detail": "Invalid username or password format"})
    return await request_validation_exception_handler(request, error)

@app.get("/health")
def health_check() ->dict[str, str]:
    return {"status": "ok"}

@app.post("/profiles",status_code=201)
def create_profile(profile: LearnerProfileCreate, user: CurrentUser) -> LearnerProfileRead:
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO learner_profiles (
                    user_id, python_level, ai_level, learning_goal, weekly_hours
                )
                VALUES (%s, %s, %s, %s, %s)
                RETURNING id, python_level, ai_level, learning_goal,
                          weekly_hours, created_at
                """,
                (
                    user.id,
                    profile.python_level,
                    profile.ai_level,
                    profile.learning_goal,
                    profile.weekly_hours,
                ),
            )
            return LearnerProfileRead.model_validate(cursor.fetchone())

@app.get("/profiles/{profile_id}")
def read_profile(user: CurrentUser, profile_id: int = Path(gt=0)) -> LearnerProfileRead:
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT id, python_level, ai_level, learning_goal,
                       weekly_hours, created_at
                FROM learner_profiles
                WHERE id = %s AND user_id = %s
                """,
                (profile_id, user.id),
            )
            row = cursor.fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Learner profile not found")

    return LearnerProfileRead.model_validate(row)

@app.get("/diagnostics/questions")
def list_diagnostic_questions():
    return [
        {
            "id": question_id,
            "topic": question_data["topic"],
            "prompt": question_data["prompt"],
            "options": question_data["options"],
        }
        for question_id, question_data in QUESTIONS.items()
    ]

@app.post("/diagnostics")
def submit_diagnostic(submission: DiagnosticSubmission, user: CurrentUser):
    try:
        result = grade_diagnostic(submission.answers)
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error

    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                INSERT INTO diagnostic_results (
                    profile_id, score, total, incorrect_question_ids
                )
                SELECT id, %s, %s, %s::text[]
                FROM learner_profiles
                WHERE id = %s AND user_id = %s
                RETURNING id
                """,
                (
                    result["score"],
                    result["total"],
                    result["incorrect_question_ids"],
                    submission.profile_id,
                    user.id,
                ),
            )
            saved = cursor.fetchone()

    if saved is None:
        raise HTTPException(status_code=404, detail="Learner profile not found")

    return {"id": saved["id"], "profile_id": submission.profile_id, **result}


@app.get("/diagnostics/{diagnostic_id}")
def read_diagnostic(user: CurrentUser, diagnostic_id: int = Path(gt=0)) -> DiagnosticResultRead:
    with get_connection() as connection:
        with connection.cursor(row_factory=dict_row) as cursor:
            cursor.execute(
                """
                SELECT result.id, result.profile_id, result.score, result.total,
                       result.incorrect_question_ids, result.created_at
                FROM diagnostic_results AS result
                JOIN learner_profiles AS profile ON profile.id = result.profile_id
                WHERE result.id = %s AND profile.user_id = %s
                """,
                (diagnostic_id, user.id),
            )
            row = cursor.fetchone()

    if row is None:
        raise HTTPException(status_code=404, detail="Diagnostic result not found")

    return DiagnosticResultRead.model_validate(row)


@app.get("/diagnostics/{diagnostic_id}/recommendations")
def read_study_recommendations(user: CurrentUser, diagnostic_id: int = Path(gt=0)) -> list[str]:
    result = read_diagnostic(user, diagnostic_id)
    return recommend_study(result.incorrect_question_ids)


@app.get("/diagnostics/{diagnostic_id}/learning-plan")
def read_learning_plan(user: CurrentUser, diagnostic_id: int = Path(gt=0)) -> LearningPlanRead:
    result = read_diagnostic(user, diagnostic_id)
    profile = read_profile(user, result.profile_id)
    tasks = recommend_study_tasks(result.incorrect_question_ids)
    minutes_per_step = min(30, profile.weekly_hours * 60 // len(tasks))

    return LearningPlanRead(
        diagnostic_id=result.id,
        profile_id=profile.id,
        learning_goal=profile.learning_goal,
        weekly_hours=profile.weekly_hours,
        steps=[
            LearningPlanStep(
                task=task,
                estimated_minutes=minutes_per_step,
                resources=[resource for resource in LEARNING_RESOURCES if resource.topic in topics],
            )
            for task, topics in tasks
        ],
    )


@app.get("/learning-resources")
def list_learning_resources(topic: LearningTopic | None = None) -> list[LearningResourceRead]:
    return [
        resource
        for resource in LEARNING_RESOURCES
        if topic is None or resource.topic == topic
    ]


@app.get("/learning-resources/search")
def search_learning_resources(
    search_query: str = Query(alias="q", min_length=1, max_length=100, pattern=r"\S"),
) -> list[LearningResourceRead]:
    return find_learning_resources(search_query)


@app.get("/knowledge/search")
def search_knowledge(
    search_query: str = Query(alias="q", min_length=1, max_length=100, pattern=r"\S"),
) -> list[KnowledgePassageRead]:
    return find_knowledge_passages(search_query)


@app.post("/rag/context")
def preview_rag_context(request: RagContextRequest) -> RagContextRead:
    return build_rag_context(request.question, request.search_query)


@app.post("/rag/answer", responses={429: {"description": "Model call limit exceeded"}})
def answer_question(request: RagContextRequest, user: CurrentUser) -> RagAnswerRead:
    try:
        return answer_from_knowledge(request.question, request.search_query, user_id=user.id)
    except ModelRateLimited as error:
        raise HTTPException(
            status_code=429, detail="Model call limit exceeded", headers={"Retry-After": str(error.retry_after)}
        ) from error
    except ModelLimitUnavailable as error:
        raise HTTPException(status_code=503, detail="Model limit storage is unavailable") from error
    except RagModelNotConfiguredError as error:
        raise HTTPException(status_code=503, detail="RAG model is not configured") from error
    except RagModelResponseError as error:
        raise HTTPException(status_code=502, detail="RAG model call or response validation failed") from error


@app.post("/rag/verified-answer", responses={429: {"description": "Model call limit exceeded"}})
def answer_verified_question(request: RagQuestion, user: CurrentUser) -> VerifiedRagAnswerRead:
    trace = RagTrace()
    headers = {"X-Trace-ID": trace.trace_id}
    try:
        return answer_with_verification(request.question, user.id, trace=trace)
    except ModelRateLimited as error:
        headers["Retry-After"] = str(error.retry_after)
        raise HTTPException(status_code=429, detail="Model call limit exceeded", headers=headers) from error
    except ModelLimitUnavailable as error:
        raise HTTPException(status_code=503, detail="Model limit storage is unavailable", headers=headers) from error
    except RagRetrievalError as error:
        raise HTTPException(status_code=503, detail="RAG vector retrieval is unavailable", headers=headers) from error
    except RagModelNotConfiguredError as error:
        raise HTTPException(status_code=503, detail="RAG model is not configured", headers=headers) from error
    except RagModelResponseError as error:
        raise HTTPException(
            status_code=502, detail="RAG model call or response validation failed", headers=headers
        ) from error


@app.get("/model-usage/me")
def read_model_usage(user: CurrentUser, response: Response) -> ModelUsageRead:
    response.headers["Cache-Control"] = "no-store"
    try:
        return get_model_usage(user.id)
    except (psycopg.Error, OSError, KeyError) as error:
        raise HTTPException(status_code=503, detail="Model usage storage is unavailable") from error


@app.get("/model-usage/me/breakdown")
def read_model_usage_breakdown(user: CurrentUser, response: Response) -> list[ModelUsageGroupRead]:
    response.headers["Cache-Control"] = "no-store"
    try:
        return get_model_usage_breakdown(user.id)
    except (psycopg.Error, OSError, KeyError) as error:
        raise HTTPException(status_code=503, detail="Model usage storage is unavailable") from error


@app.get("/traces/{trace_id}")
def read_trace(trace_id: UUID, user: CurrentUser) -> RagTraceRead:
    try:
        trace = get_trace(trace_id, user.id)
    except (psycopg.Error, OSError, KeyError) as error:
        raise HTTPException(status_code=503, detail="Trace storage is unavailable") from error
    if trace is None:
        raise HTTPException(status_code=404, detail="Trace not found")
    return trace
