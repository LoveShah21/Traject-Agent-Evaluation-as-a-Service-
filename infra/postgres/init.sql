-- Traject PostgreSQL Initialization Script
-- Creates all named domain schemas per System Design §24.3 and DATABASE_DESIGN.md §0

CREATE EXTENSION IF NOT EXISTS "pgcrypto";
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE SCHEMA IF NOT EXISTS identity;
CREATE SCHEMA IF NOT EXISTS core;
CREATE SCHEMA IF NOT EXISTS datasets;
CREATE SCHEMA IF NOT EXISTS evaluation;
CREATE SCHEMA IF NOT EXISTS regression;
CREATE SCHEMA IF NOT EXISTS tracing;
