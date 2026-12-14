CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    username TEXT NOT NULL UNIQUE CHECK (username ~ '^[a-z0-9_]{3,32}$'),
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS revoked_tokens (
    token_id UUID PRIMARY KEY,
    expires_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS revoked_tokens_expires_at_idx ON revoked_tokens (expires_at);

CREATE TABLE IF NOT EXISTS login_rate_limits (
    source_hash BYTEA PRIMARY KEY,
    attempts INTEGER NOT NULL CHECK (attempts > 0),
    reset_at TIMESTAMPTZ NOT NULL
);

CREATE INDEX IF NOT EXISTS login_rate_limits_reset_at_idx ON login_rate_limits (reset_at);

CREATE TABLE IF NOT EXISTS model_rate_limits (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    calls INTEGER NOT NULL CHECK (calls > 0),
    reset_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS model_token_usage (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trace_id UUID,
    stage TEXT NOT NULL CHECK (stage IN ('verification', 'generation')),
    model TEXT NOT NULL,
    prompt_tokens INTEGER CHECK (prompt_tokens >= 0),
    completion_tokens INTEGER CHECK (completion_tokens >= 0),
    total_tokens BIGINT GENERATED ALWAYS AS (prompt_tokens::bigint + completion_tokens) STORED,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CHECK ((prompt_tokens IS NULL) = (completion_tokens IS NULL))
);

CREATE INDEX IF NOT EXISTS model_token_usage_user_time_idx ON model_token_usage (user_id, created_at);

ALTER TABLE learner_profiles
    ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users(id) ON DELETE CASCADE;

ALTER TABLE rag_traces
    ADD COLUMN IF NOT EXISTS user_id UUID REFERENCES users(id) ON DELETE CASCADE;
