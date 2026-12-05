# Traject — Ubiquitous Language Specification

**Domain-Driven Design (DDD) Strategic & Tactical Domain Language**  
*System:* **Traject — Agent Evaluation-as-a-Service Platform**  
*Version:* `1.0.0`  
*Specification Date:* October 2026  
*Status:* Official / Normative  
*Repository Reference:* [Traject Repository](https://github.com/LoveShah21/Traject-Agent-Evaluation-as-a-Service-)

---

## 1. Executive Summary & Purpose

The purpose of this document is to establish a rigorous, formal, and unambiguous **Ubiquitous Language** for the **Traject** platform in accordance with Domain-Driven Design (DDD) principles. 

In modern agentic AI engineering, evaluation often suffers from vague vocabulary and inconsistent mental models—such as conflating raw distributed traces with behavioral trajectories, or mistaking non-deterministic replay simulations for ground-truth offline evaluations. 

This document defines the shared, canonical vocabulary used universally across domain experts, software architects, machine learning engineers, and dashboard interfaces. Every term defined here maps strictly to database schemas (PostgreSQL, ClickHouse), asynchronous message payloads (Redis Streams), and domain service contracts (`packages/*`, `apps/*`).

---

## 2. Domain Vision Statement & Problem Space

### 2.1 The Problem
Evaluating autonomous LLM agents in production environments presents acute architectural challenges:
1. **The Replay Fallacy:** Traditional LLM evaluations rely on re-running or re-executing agents against mock environments. In production, agents interact with dynamic external tools, databases, third-party APIs, and mutating environments. Replaying agents is brittle, expensive, causes unwanted side effects, and fails to reflect reality.
2. **Outcome-Only Blindness:** Looking solely at the final output string masks catastrophic intermediate failures, such as hallucinated tool arguments, redundant retry loops, unsafe unauthorized API calls, or severe token wastage.
3. **Statistical Noise vs. True Regressions:** Non-deterministic generation causes metric fluctuations. Teams lack rigorous Statistical Process Control (SPC) to distinguish expected stochastic variance from genuine behavioral regressions.

### 2.2 The Solution: Traject
**Traject is an Agent Evaluation-as-a-Service Platform** that evaluates agent quality **offline directly from OpenTelemetry (OTLP) execution traces** without re-executing or mocking external dependencies. 

Traject reconstructs execution trees and chronologically ordered trajectories from traces, executes deterministic validators and rubric-governed LLM-as-judge evaluators against versioned golden datasets, tracks quality over time via Statistical Process Control (Shewhart control limits and Western Electric rules), and isolates regressions across four explicit root-cause drift dimensions.

---

## 3. Strategic Subdomain Classification

The Traject domain is decomposed into three strategic subdomain categories:

| Subdomain | Classification | Strategic Rationale | Primary Technology & Code Reference |
| :--- | :--- | :--- | :--- |
| **Trajectory Normalization & Reconstruction** | **Core Domain** | Converts raw, heterogeneous OTLP span trees into deterministic, ordered, canonical agent action graphs. Provides unique IP and competitive differentiation. | `packages/trajectory`, `traject_trajectory.normalizer`, `traject_trajectory.reconstruction` |
| **Evaluation Engine & LLM Judges** | **Core Domain** | Executes deterministic invariant checks and structured LLM-as-judge rubrics, producing verifiable structured evidence linked to spans. | `packages/evaluator-sdk`, `traject_evaluator_sdk.evaluators` |
| **Statistical Process Control & RCA** | **Core Domain** | Applies industrial SPC rules (Shewhart limits, Western Electric rules) and 4D causal attribution (Prompt, Model, Tool, Retrieval) to detect regressions. | `packages/regression`, `traject_regression.spc`, `traject_regression.rca`, `traject_regression.statistics` |
| **Golden Dataset Lifecycle** | **Supporting Domain** | Manages versioned, immutable ground-truth evaluation cases, expected outputs, and golden trajectories with content hashing. | PostgreSQL `datasets.*`, `apps/api/src/api/routers/datasets.py` |
| **Evaluation Run Orchestration** | **Supporting Domain** | Decouples evaluation triggers from distributed worker execution via partitioned asynchronous pipelines. | Redis Streams (`traject:evaluation:jobs`), `apps/worker` |
| **Trace Ingestion & Telemetry Plane** | **Generic / Platform** | High-throughput OpenTelemetry collector ingestion and columnar trace storage. Standardized OTLP telemetry handling. | OpenTelemetry Collector, ClickHouse `spans` table |
| **Tenancy, Identity & RBAC** | **Generic / Platform** | Multi-tenant organization boundaries, workspace isolation, API keys, and role-based permissions. | PostgreSQL `identity.*`, `core.*`, FastAPI security middleware |
| **Artifact & Report Storage** | **Generic / Platform** | S3/MinIO object storage for immutable markdown, JSON summaries, and downloadable audit archives. | MinIO / AWS S3 (`traject-reports`), `api.services.storage_service` |

---

## 4. Bounded Context Map & Context Relationships

The system is partitioned into explicit **Bounded Contexts** with strict interfaces:

```mermaid
flowchart TD
    subgraph Ingestion_Context["Trace Ingestion Context (ClickHouse)"]
        A[Agent Under Evaluation] -->|OTLP gRPC/HTTP| B[OTel Collector]
        B -->|Batch Insert| C[(ClickHouse spans)]
    end

    subgraph Trajectory_Context["Trajectory Reconstruction Context"]
        C -->|Raw Spans Query| D[Span Normalizer]
        D -->|Graph Reconstructor| E[Canonical Session Trajectory]
        E -->|Hasher| F[Trajectory Hash]
    end

    subgraph Dataset_Context["Golden Dataset Context (PostgreSQL)"]
        G[(datasets.datasets)] --> H[(datasets.dataset_versions)]
        H --> I[(datasets.dataset_cases)]
    end

    subgraph Evaluation_Context["Evaluation & Judging Context"]
        E -.->|Session Data| J[Evaluation Orchestrator]
        I -.->|Ground Truth Criteria| J
        J --> K[Deterministic Evaluators]
        J --> L[LLM-as-Judge Evaluator]
        K --> M[Structured Evidence]
        L --> M
        M --> N[(evaluation.evaluation_results)]
    end

    subgraph Regression_Context["Statistical Regression & RCA Context"]
        N --> O[Statistical Aggregator]
        O --> P[SPC Control Chart Engine]
        O --> Q[Welch t-test & Cohen d]
        P --> R{Regression Detected?}
        R -->|Yes| S[RCA Engine: 4D Attribution]
        R -->|No| T[Score Trend Update]
        S --> U[(regression.regression_events)]
    end

    subgraph Reporting_Context["Reporting & Storage Context"]
        U --> V[Markdown/JSON Report Generator]
        V --> W[(MinIO / S3: traject-reports)]
    end
```

### Context Integration Contracts:
- **Telemetry Ingestion $\rightarrow$ Trajectory Reconstruction:** Anti-Corruption Layer (ACL) that translates arbitrary OpenTelemetry span attributes into typed `CanonicalEvent` instances.
- **Trajectory + Datasets $\rightarrow$ Evaluation:** Open Host Service / Published Language passing immutable session trajectories and versioned evaluation cases.
- **Evaluation $\rightarrow$ Regression:** Upstream-Downstream Customer-Supplier relationship feeding immutable run results into statistical hypothesis engines.

---

## 5. Ubiquitous Language Glossary

### 5.1 Pillar I: Telemetry, Observability & Ingestion

#### OpenTelemetry (OTLP)
- **Bounded Context:** Trace Ingestion Context
- **DDD Classification:** Published Language / External Telemetry Standard
- **Definition:** The vendor-neutral industry standard protocol and data model for distributed tracing. Traject accepts OTLP JSON and protobuf over HTTP (`POST /v1/traces`) and gRPC.
- **Anti-Pattern / Confusion:** Traject does **not** introduce proprietary agent telemetry protocols; standard OpenTelemetry tracing is strictly required.

#### Raw Span (`SpanRecord`)
- **Bounded Context:** Trace Ingestion Context
- **DDD Classification:** Value Object / Analytical Record
- **Definition:** A single recorded execution segment representing a timed operation within the agent system (e.g., HTTP call, internal method, LLM inference). Persisted immutably in ClickHouse's columnar `spans` table with timing, duration, resource attributes, and raw JSON strings.
- **Database / Code Entity:** ClickHouse `default.spans`, `traject_schemas.events.SpanRecord`
- **Invariants:** Identified by a 16-hex-character `span_id` within a 32-hex-character `trace_id`.

#### Span Kind (`SpanKind`)
- **Bounded Context:** Trace Ingestion Context
- **DDD Classification:** Enumeration
- **Definition:** Categorization of the span's boundary role conforming to OpenTelemetry specifications: `INTERNAL`, `CLIENT`, `SERVER`, `PRODUCER`, `CONSUMER`.
- **Code Reference:** `traject_schemas.events.SpanKind`

---

### 5.2 Pillar II: Session & Trajectory Reconstruction

#### Trace (`Trace`)
- **Bounded Context:** Trajectory Reconstruction Context
- **DDD Classification:** Entity
- **Definition:** The complete directed acyclic graph (DAG) of spans sharing a single unique `trace_id`, capturing all distributed operations spawned from an initial root request.
- **Database Entity:** PostgreSQL `tracing.traces`

#### Agent Session (`Session`)
- **Bounded Context:** Trajectory Reconstruction Context
- **DDD Classification:** Aggregate Root
- **Definition:** A distinct business-level interaction or conversational turn executed by an agent, bound to a specific evaluation case (`case_id`) and derived from an underlying trace. A session reconciles trace telemetry into an evaluatable entity.
- **Database Entity:** PostgreSQL `tracing.sessions`
- **Invariants:** 
  - Belongs to exactly one `project_id` and `agent_version_id`.
  - Maintains a foreign-key link to `tracing.traces(trace_id)`.
  - May be linked to an expected `datasets.dataset_cases(id)`.

#### Trajectory (`SessionTrajectory`)
- **Bounded Context:** Trajectory Reconstruction Context
- **DDD Classification:** Value Object / Domain Model
- **Definition:** The reconstructured, chronological, and causally ordered sequence of `CanonicalEvent` actions executed by an agent during a session.
- **Code Reference:** `traject_trajectory.reconstruction.SessionTrajectory`
- **Invariants:** Sibling spans are ordered deterministically by start timestamp with `span_id` as a deterministic tie-breaker.

#### Canonical Event (`CanonicalEvent`)
- **Bounded Context:** Trajectory Reconstruction Context
- **DDD Classification:** Value Object
- **Definition:** A normalized, strongly-typed representation of an agent action within a trajectory, shielding evaluators from heterogeneous raw span naming conventions.
- **Code Reference:** `traject_schemas.events.CanonicalEvent`
- **Key Attributes:** `event_id`, `trace_id`, `span_id`, `event_type`, `actor`, `name`, `tool_name`, `arguments`, `result`, `error`, `latency_ms`, `tokens_in`, `tokens_out`, `cost`, `model`.

#### Event Type (`EventType`)
- **Bounded Context:** Trajectory Reconstruction Context
- **DDD Classification:** Enumeration
- **Definition:** The fundamental behavioral classification of a canonical event:
  - `LLM_CALL`: Model generation invocation (prompt tokens, completion tokens, model name).
  - `TOOL_CALL`: External tool/function execution (tool name, parsed arguments, returned payload).
  - `RETRIEVAL`: Context lookup or vector search operation (query, retrieved chunks/documents).
  - `AGENT_DECISION`: Explicit internal thought, routing step, or branching decision.
  - `ERROR`: Unhandled exception, HTTP error, or tool execution failure.
  - `METADATA`: Non-behavioral operational annotation.

#### Trajectory Hash (`trajectory_hash`)
- **Bounded Context:** Trajectory Reconstruction Context
- **DDD Classification:** Value Object
- **Definition:** A deterministic SHA-256 hash computed over the normalized sequence of event types, tool names, and semantic argument structures within a session. Used for trajectory memoization, equivalence checking, and deduplication.

#### Trajectory Match Mode (`MatchMode`)
- **Bounded Context:** Trajectory Reconstruction Context
- **DDD Classification:** Enumeration
- **Definition:** The algorithmic policy applied when comparing an observed trajectory against an expected trajectory:
  - `EXACT`: Identical ordered sequence of events, tools, and normalized arguments.
  - `PARTIAL`: All expected events must appear in relative order; extraneous intermediate steps are tolerated.
  - `SEMANTIC`: Tool names and arguments are matched using configured synonym/equivalence mappings (e.g., `web_search` $\equiv$ `google_search`).
  - `CONSTRAINT`: Validates behavioral invariants (e.g., "authentication must precede payment", "no search after final answer").

---

### 5.3 Pillar III: Golden Datasets & Ground Truth

#### Golden Dataset (`Dataset`)
- **Bounded Context:** Golden Dataset Context
- **DDD Classification:** Entity
- **Definition:** A curated, project-scoped collection of evaluation scenarios representing the expected production workload and benchmark standard for an agent.
- **Database Entity:** PostgreSQL `datasets.datasets`

#### Dataset Version (`DatasetVersion`)
- **Bounded Context:** Golden Dataset Context
- **DDD Classification:** Aggregate Root (Versioned)
- **Definition:** An **immutable snapshot** of a golden dataset at a point in time, identified by a semantic version string (e.g., `v1.2.0`) and cryptographically locked with a `manifest_hash`.
- **Database Entity:** PostgreSQL `datasets.dataset_versions`
- **Invariants:** Once referenced by any `EvaluationRun`, a dataset version is strictly read-only and can never be modified or deleted.

#### Evaluation Case (`DatasetCase`)
- **Bounded Context:** Golden Dataset Context
- **DDD Classification:** Entity
- **Definition:** A single test scenario within a dataset version. Contains the task input, expected output criteria, optional expected trajectory, constraints, and human-annotated metadata.
- **Database Entity:** PostgreSQL `datasets.dataset_cases`
- **Key Attributes:** `case_id`, `input` (JSONB), `expected_output` (TEXT), `expected_trajectory` (JSONB), `constraints` (JSONB), `labels` (JSONB).

#### Case Step (`DatasetCaseStep`)
- **Bounded Context:** Golden Dataset Context
- **DDD Classification:** Value Object
- **Definition:** An individual expected milestone or tool call within an evaluation case's multi-step trajectory, defining step order, target tool, and expected arguments.
- **Database Entity:** PostgreSQL `datasets.dataset_case_steps`

---

### 5.4 Pillar IV: Evaluators & Judging

#### Evaluator (`Evaluator`)
- **Bounded Context:** Evaluation Context
- **DDD Classification:** Entity
- **Definition:** A logical scoring module that evaluates an observed agent session against defined rules, schemas, or reference criteria.
- **Database Entity:** PostgreSQL `evaluation.evaluators`

#### Evaluator Type (`EvaluatorType`)
- **Bounded Context:** Evaluation Context
- **DDD Classification:** Enumeration
- **Definition:**
  - `DETERMINISTIC`: Pure, algorithmic, reproducible code validators (Exact match, JSON schema, tool call validity, latency thresholds, token budget).
  - `LLM_JUDGE`: Large Language Model acting as an evaluator, guided by an explicit prompt rubric and emitting structured JSON verdicts.
  - `COMPOSITE`: A weighted aggregation formula combining multiple individual evaluator scores into a holistic metric.

#### Evaluator Version (`EvaluatorVersion`)
- **Bounded Context:** Evaluation Context
- **DDD Classification:** Aggregate Root (Versioned)
- **Definition:** An immutable configuration snapshot of an evaluator, locking its execution code, rubric text, prompt hash, model provider, and temperature.
- **Database Entity:** PostgreSQL `evaluation.evaluator_versions`

#### LLM Judge Rubric (`Rubric`)
- **Bounded Context:** Evaluation Context
- **DDD Classification:** Value Object
- **Definition:** The formal criteria, scoring scale (0.0 to 1.0), grading guidelines, and few-shot examples provided to an LLM Judge to enforce objective and reproducible evaluations.

#### Evaluation Result (`EvaluationResult`)
- **Bounded Context:** Evaluation Context
- **DDD Classification:** Aggregate Root
- **Definition:** The recorded outcome of executing a single evaluator version against a single session and dataset case.
- **Database Entity:** PostgreSQL `evaluation.evaluation_results`
- **Key Fields:** `score` (Float $\in [0.0, 1.0]$), `status` (`PASSED`, `FAILED`, `ERROR`, `SKIPPED`), `duration_ms`, `metadata` (JSONB).

#### Structured Evidence (`StructuredEvidence`)
- **Bounded Context:** Evaluation Context
- **DDD Classification:** Value Object
- **Definition:** Explicit, verifiable attribution details attached to an evaluation failure or score penalty, pointing directly to the offending span ID, field path, expected value, and observed value.
- **Database Entity:** PostgreSQL `evaluation.evaluation_evidence`
- **Code Reference:** `traject_schemas.evidence.StructuredEvidence`

#### Evidence Type (`EvidenceType`)
- **Bounded Context:** Evaluation Context
- **DDD Classification:** Enumeration
- **Definition:** Canonical taxonomy of failure mechanisms:
  - `wrong_tool`: Agent called an incorrect tool.
  - `missing_event`: A required tool call or action was omitted.
  - `unexpected_event`: Extraneous or prohibited action occurred.
  - `wrong_order`: Actions executed in an invalid chronological sequence.
  - `invalid_arguments`: Tool arguments violated schemas or constraints.
  - `constraint_violation`: Specific domain rule violated (e.g. safety rule).
  - `extra_retries`: Excessive failure/retry cycles observed.
  - `rubric_mismatch`: LLM Judge penalized output based on rubric.
  - `schema_violation`: Output failed JSON or structural validation.

---

### 5.5 Pillar V: Evaluation Execution & Orchestration

#### Evaluation Run (`EvaluationRun`)
- **Bounded Context:** Evaluation Orchestration Context
- **DDD Classification:** Aggregate Root
- **Definition:** An immutable execution batch evaluating a specific `agent_version_id` against a specific `dataset_version_id` using a defined set of `evaluator_version` configurations.
- **Database Entity:** PostgreSQL `evaluation.evaluation_runs`
- **Run Lifecycle States:** `PENDING` $\rightarrow$ `RUNNING` $\rightarrow$ `COMPLETED` | `FAILED` | `CANCELLED`.
- **Invariants:** 
  - Once `COMPLETED`, a run's aggregate scores, case results, and metadata are permanent and immutable.
  - References an optional `baseline_run_id` for automated statistical regression comparison.

#### Candidate Run vs. Baseline Run
- **Bounded Context:** Evaluation Orchestration Context
- **DDD Classification:** Domain Roles
- **Definition:**
  - **Baseline Run:** A previously completed, accepted, high-quality evaluation run designated as the reference standard.
  - **Candidate Run:** A newly evaluated run (e.g. testing a new prompt, new model, or new code version) being compared against the baseline.

#### Evaluation Job
- **Bounded Context:** Evaluation Orchestration Context
- **DDD Classification:** Value Object / Queue Message
- **Definition:** An atomic unit of work dispatched over Redis Streams (`traject:evaluation:jobs`) instructing an evaluation worker to execute one evaluator on one session.

---

### 5.6 Pillar VI: Statistical Process Control & Root Cause Analysis

#### Statistical Process Control (SPC)
- **Bounded Context:** Statistical Regression & RCA Context
- **DDD Classification:** Domain Methodology
- **Definition:** Industrial statistical technique applied to evaluate whether agent performance variations represent expected non-deterministic noise or statistically significant behavioral degradation.

#### Shewhart Control Chart
- **Bounded Context:** Statistical Regression & RCA Context
- **DDD Classification:** Domain Model
- **Definition:** A process behavior chart plotting historical run scores against:
  - **Center Line (CL):** Historical baseline mean ($\mu$).
  - **Upper Control Limit (UCL):** $\min(1.0, \mu + 3\sigma)$.
  - **Lower Control Limit (LCL):** $\max(0.0, \mu - 3\sigma)$.
- **Code Reference:** `traject_regression.spc.compute_spc_limits`

#### Western Electric Rules
- **Bounded Context:** Statistical Regression & RCA Context
- **DDD Classification:** Domain Rules
- **Definition:** Set of decision rules evaluated against the score series:
  - **Rule 1 (3-Sigma Violation):** Any point falling below LCL $\rightarrow$ `CRITICAL` severity.
  - **2-Sigma Warning:** Point falling between $2\sigma$ and $3\sigma$ below the mean $\rightarrow$ `WARNING` severity.
  - **Rule 2 (Trend Rule):** 6 consecutive points steadily decreasing $\rightarrow$ `WARNING` severity.
  - **Rule 3 (Mean Shift):** 9 consecutive points on one side of the center line $\rightarrow$ `WARNING` severity.
  - **Absolute Drop Override:** Immediate drop $\ge 0.15$ triggers `CRITICAL`; drop $\ge 0.05$ triggers `WARNING`.

#### Effect Size ($\text{Cohen's } d$)
- **Bounded Context:** Statistical Regression & RCA Context
- **DDD Classification:** Value Object / Statistical Metric
- **Definition:** Standardized difference between candidate and baseline means divided by pooled standard deviation ($d = \frac{\mu_{\text{cand}} - \mu_{\text{base}}}{s_{\text{pooled}}}$). Quantifies *practical significance* independent of sample size.

#### Bootstrap Confidence Interval
- **Bounded Context:** Statistical Regression & RCA Context
- **DDD Classification:** Value Object
- **Definition:** Non-parametric 95% confidence interval generated from 2,000 bootstrap resamples with a fixed random seed (`20260903`) to ensure auditability and deterministic reproducibility.

#### Regression Event (`RegressionEvent`)
- **Bounded Context:** Statistical Regression & RCA Context
- **DDD Classification:** Aggregate Root
- **Definition:** An official domain notification recorded when a candidate run violates SPC limits, exceeds regression drop thresholds, or fails Welch's $t$-test at $\alpha = 0.05$.
- **Database Entity:** PostgreSQL `regression.regression_events`
- **Severities:** `INFO`, `WARNING`, `CRITICAL`.

#### Root Cause Analysis (RCA) Engine
- **Bounded Context:** Statistical Regression & RCA Context
- **DDD Classification:** Domain Service
- **Definition:** Diagnostic attribution engine that inspects failing evaluation results and version differentials to apportion causal probability across four standardized dimensions:
  1. **Prompt Drift (`prompt_drift`):** Degradation attributable to modifications in system prompts, instructions, or template token distributions.
  2. **Model Drift (`model_drift`):** Degradation caused by provider updates, model version changes (e.g. `gpt-4o-2024-05-13` to `gpt-4o-2024-08-06`), or provider-side silent weights changes.
  3. **Tool Interface Shift (`tool_shift`):** Degradation caused by mutated tool schemas, altered parameter types, or breaking API contracts.
  4. **Knowledge Retrieval Drift (`retrieval_drift`):** Degradation stemming from stale RAG vector indexes, changed chunk rankings, or missing reference documents.
- **Code Reference:** `traject_regression.rca.analyze_root_cause`

---

### 5.7 Pillar VII: Tenancy, Governance & Security

#### Workspace (`Workspace`)
- **Bounded Context:** Tenancy & Core Governance Context
- **DDD Classification:** Aggregate Root
- **Definition:** Top-level multi-tenant isolation container representing an organization or enterprise account.
- **Database Entity:** PostgreSQL `core.workspaces`

#### Project (`Project`)
- **Bounded Context:** Tenancy & Core Governance Context
- **DDD Classification:** Entity
- **Definition:** An operational workspace partition encapsulating an agent system, its datasets, evaluators, traces, and regression history.
- **Database Entity:** PostgreSQL `core.projects`

#### Agent (`Agent`)
- **Bounded Context:** Tenancy & Core Governance Context
- **DDD Classification:** Entity
- **Definition:** The high-level entity representing the autonomous software program being evaluated.
- **Database Entity:** PostgreSQL `core.agents`

#### Agent Version (`AgentVersion`)
- **Bounded Context:** Tenancy & Core Governance Context
- **DDD Classification:** Aggregate Root (Versioned)
- **Definition:** An immutable, audited deployment descriptor of an agent, uniquely defined by its git `commit_sha`, LLM `model_name`, and cryptographic `prompt_hash`.
- **Database Entity:** PostgreSQL `core.agent_versions`

#### Workspace Role (`WorkspaceRole`)
- **Bounded Context:** Identity & Access Management Context
- **DDD Classification:** Enumeration
- **Definition:** Hierarchical RBAC authorization tier:
  - `OWNER`: Full administrative, billing, and organizational authority.
  - `ADMIN`: User management, workspace configuration, and project management.
  - `ENGINEER`: Create/update datasets, evaluators, triggers evaluation runs, and acknowledge regressions.
  - `VIEWER`: Read-only access to dashboards, reports, and run metrics.

#### API Key (`ApiKey`)
- **Bounded Context:** Identity & Access Management Context
- **DDD Classification:** Value Object / Auth Credential
- **Definition:** Cryptographic Bearer token used for programmatic authentication. Keys are hashed using SHA-256 (`key_hash`) before storage; plaintext tokens are never stored.

---

## 6. Disambiguation Matrix & Anti-Terms

To prevent pervasive conceptual errors, the following table explicitly contrasts easily confused domain terms:

| Canonical Term | Commonly Confused With | Why They Are NOT the Same (Strict Boundary) |
| :--- | :--- | :--- |
| **Trajectory** | Raw Trace | A *Trace* is an uncurated graph of distributed spans across infrastructure. A *Trajectory* is a reconstructed, chronologically ordered, semantically typed sequence of domain agent actions. |
| **Session** | Trace | A *Trace* is purely an OpenTelemetry telemetry identifier. A *Session* is a domain-level conversational turn bound to an evaluation case and evaluated against ground truth. |
| **Offline Evaluation** | Replay Evaluation | *Replay Evaluation* re-executes the agent code and makes live external API calls (flaky and mutating). *Offline Evaluation* evaluates recorded execution traces immutably without re-running code. |
| **Evaluation Run** | Agent Execution | An *Agent Execution* is the real-time execution of the agent in staging/production. An *Evaluation Run* is the batch evaluation process that assesses collected traces against a dataset. |
| **Regression Event** | Bug / Test Failure | A *Test Failure* is a single case failing a criterion. A *Regression Event* is a statistically confirmed aggregate score decline violating SPC limits or statistical hypothesis tests ($p < 0.05$). |
| **Evaluator** | Evaluated Model | The *Evaluated Model* is the LLM powering the agent under test. The *Evaluator* is the testing mechanism (code or judge LLM) measuring the agent's performance. |
| **Structured Evidence** | Log Message | A *Log Message* is unstructured diagnostic text. *Structured Evidence* is typed, relational data linking failure modes to specific span IDs, field paths, and expected values. |
| **Golden Dataset** | Training Dataset | A *Training Dataset* fine-tunes model weights. A *Golden Dataset* is a locked, versioned ground-truth benchmark used strictly for evaluation and regression tracking. |

---

## 7. Technical Implementation Mapping

The following table provides the cross-layer mapping from DDD Ubiquitous Language terms to concrete codebase implementations:

| Domain Term | PostgreSQL Schema & Table | ClickHouse Object | Pydantic Schema / Class | Python Package & Module |
| :--- | :--- | :--- | :--- | :--- |
| **Workspace** | `core.workspaces` | — | `Workspace` | `apps/api/src/api/services/project_service.py` |
| **Project** | `core.projects` | — | `Project` | `apps/api/src/api/v1/projects.py` |
| **Agent Version** | `core.agent_versions` | — | `AgentVersion` | `apps/api/src/api/v1/projects.py` |
| **Raw Span** | — | `default.spans` | `SpanRecord` | `packages/schemas/src/traject_schemas/events.py` |
| **Trace** | `tracing.traces` | — | `Trace` | `apps/api/src/api/v1/traces.py` |
| **Session** | `tracing.sessions` | — | `Session` | `apps/api/src/api/v1/sessions.py` |
| **Canonical Event** | — | — | `CanonicalEvent`, `EventType` | `packages/schemas/src/traject_schemas/events.py` |
| **Trajectory** | — | — | `SessionTrajectory` | `packages/trajectory/src/traject_trajectory/reconstruction.py` |
| **Trajectory Match** | — | — | `TrajectoryMatchResult`, `MatchMode` | `packages/trajectory/src/traject_trajectory/matcher.py` |
| **Dataset Version** | `datasets.dataset_versions` | — | `DatasetVersion` | `apps/api/src/api/v1/datasets.py` |
| **Dataset Case** | `datasets.dataset_cases` | — | `DatasetCase` | `apps/api/src/api/v1/datasets.py` |
| **Evaluator Version**| `evaluation.evaluator_versions` | — | `EvaluatorVersion` | `apps/api/src/api/v1/evaluations.py` |
| **Evaluation Run** | `evaluation.evaluation_runs` | — | `EvaluationRun` | `apps/api/src/api/v1/evaluations.py` |
| **Evaluation Result**| `evaluation.evaluation_results` | — | `EvaluationResultSchema` | `packages/schemas/src/traject_schemas/evaluators.py` |
| **Structured Evidence**| `evaluation.evaluation_evidence` | — | `StructuredEvidence`, `EvidenceType` | `packages/schemas/src/traject_schemas/evidence.py` |
| **SPC Limits** | — | — | `SPCMetrics` | `packages/regression/src/traject_regression/spc.py` |
| **Statistical Comp** | — | — | `ComparisonResult`, `ScoreDistribution`| `packages/regression/src/traject_regression/statistics.py` |
| **Regression Event** | `regression.regression_events` | — | `RegressionEvent` | `apps/api/src/api/v1/regressions.py` |
| **RCA Attribution** | JSONB in `regression_events` | — | `RootCauseAnalysisResult` | `packages/regression/src/traject_regression/rca.py` |
| **Report Artifact** | `regression.evaluation_reports` | — | `EvaluationReport` | `apps/api/src/api/services/storage_service.py` |

---

## 8. Git Submission & Google Form Instructions

This specification file (`UBIQUITOUS_LANGUAGE.md`) satisfies the project milestone requiring formal submission of the Domain Language file.

### 8.1 Instructions for Group Leader

1. **Verify Local Git Status & Commit:**
   Ensure the file is present in the repository root and committed:
   ```bash
   git add UBIQUITOUS_LANGUAGE.md docs/UBIQUITOUS_LANGUAGE.md
   git commit -m "docs: establish Domain-Driven Design ubiquitous language specification (UBIQUITOUS_LANGUAGE.md)"
   ```

2. **Push to Remote GitHub Repository:**
   Push to the `main` branch:
   ```bash
   git push origin main
   ```

3. **Obtain the Direct GitHub File URL:**
   Once pushed, the canonical permalink for the file is:
   ```
   https://github.com/LoveShah21/Traject-Agent-Evaluation-as-a-Service-/blob/main/UBIQUITOUS_LANGUAGE.md
   ```

4. **Update the Project Google Form:**
   - Open the Google Form submitted previously by the group leader.
   - Locate the submission field designated for:
     > **"Domain Language file link"** / **"UBIQUITOUS_LANGUAGE.md link"** / **"Project GitHub link for domain language"**
   - Paste the direct file URL:
     `https://github.com/LoveShah21/Traject-Agent-Evaluation-as-a-Service-/blob/main/UBIQUITOUS_LANGUAGE.md`
   - Review and submit the form prior to the deadline (**30 Oct 2026, 11:59 PM**).
