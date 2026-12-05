-- Traject ClickHouse Initialization Script
-- Spans MergeTree table definition per DATABASE_DESIGN.md §7

CREATE DATABASE IF NOT EXISTS traject;

CREATE TABLE IF NOT EXISTS traject.spans
(
    timestamp             DateTime64(3),
    trace_id              String,
    span_id               String,
    parent_span_id        String,
    project_id            UUID,
    agent_version_id      UUID,

    span_name             String,
    span_kind             LowCardinality(String),   -- "INTERNAL","CLIENT","SERVER", etc.
    event_type            LowCardinality(String),   -- "LLM_CALL","TOOL_CALL","RETRIEVAL","ERROR"

    start_time            DateTime64(3),
    end_time              DateTime64(3),
    start_time_ns         Int64 DEFAULT 0,
    end_time_ns           Int64 DEFAULT 0,
    duration_ms           UInt32,

    model_provider        LowCardinality(String),
    model_name            LowCardinality(String),

    tool_name             String,
    tool_arguments        String,   -- JSON-encoded string; parse at query/application time
    tool_result           String,   -- JSON-encoded string

    input_tokens          UInt32,
    output_tokens         UInt32,
    total_tokens          UInt32,
    estimated_cost        Float64,

    status                LowCardinality(String),  -- "OK","ERROR"
    error_type            String,
    error_message         String,

    attributes            String,   -- JSON-encoded string of remaining OTel span attributes
    events                String,   -- JSON-encoded array of span events
    resource_attributes   String    -- JSON-encoded string of OTel resource attributes
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(timestamp)
ORDER BY (project_id, agent_version_id, trace_id, timestamp)
TTL toDateTime(timestamp) + INTERVAL 90 DAY DELETE;
