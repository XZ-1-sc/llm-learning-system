CREATE TABLE IF NOT EXISTS rag_traces (
    trace_id UUID PRIMARY KEY,
    passage_id TEXT,
    cosine_distance DOUBLE PRECISION,
    evidence_sufficient BOOLEAN,
    model_calls INTEGER NOT NULL CHECK (model_calls >= 0),
    stage_ms JSONB NOT NULL CHECK (jsonb_typeof(stage_ms) = 'object'),
    total_ms DOUBLE PRECISION NOT NULL CHECK (total_ms >= 0),
    outcome TEXT NOT NULL CHECK (outcome IN ('answered', 'insufficient_evidence', 'error')),
    failed_stage TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
