-- Migration 001: Preserve full OTLP nanosecond start/end timestamps without modifying ORDER BY (timestamp).
-- Safe for existing volumes: metadata-only ADD COLUMN with DEFAULT 0 preserves all existing span rows.
-- Queries and trajectory reconstruction fall back to stored millisecond timestamps when start_time_ns = 0;
-- sub-millisecond precision already lost in pre-migration DateTime64(3) rows cannot be recovered.

ALTER TABLE traject.spans
    ADD COLUMN IF NOT EXISTS start_time_ns Int64 DEFAULT 0 AFTER end_time,
    ADD COLUMN IF NOT EXISTS end_time_ns Int64 DEFAULT 0 AFTER start_time_ns;
