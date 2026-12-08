# Traject Design Principles: OOP, SOLID & Design Patterns

This guide maps **Object-Oriented Programming (OOP)**, **SOLID principles**, and **Software Design Patterns** directly to the classes, modules, and functions in **Traject**, so you can answer faculty questions with exact code references.

---

## 1. The Four Pillars of OOP in Traject

| OOP Pillar | How It Is Applied | Exact Code Reference |
| :--- | :--- | :--- |
| **Abstraction** | `BaseEvaluator(ABC)` defines one `@abstractmethod async def evaluate(...) -> EvaluationResultSchema`, hiding whether scoring is regex/JSON/trajectory-matching or an LLM HTTP call. Pydantic models (`CanonicalEvent`, `SpanRecord`, `SessionTrajectory`, `SPCMetrics`) abstract raw SQL/OTLP dicts. | `packages/evaluator-sdk/src/traject_evaluator_sdk/base.py`, `packages/schemas/src/traject_schemas/events.py` |
| **Encapsulation** | `DatabaseManager` encapsulates `pg_pool`, `ch_client`, and `redis_client` lifecycles. `Principal` encapsulates workspace memberships and exposes `accessible_workspace_ids()`. `AgentRunner` encapsulates OTel tracer setup and tool execution. | `apps/api/src/api/core/database.py`, `apps/api/src/api/core/security.py`, `apps/reference-agent/src/reference_agent/runner.py` |
| **Inheritance** | All 9 built-in evaluators inherit from `BaseEvaluator(ABC)` (`TrajectoryEvaluator`, `ExactMatchEvaluator`, `SafetyPolicyEvaluator`, `ToolCorrectnessEvaluator`, `LLMJudgeEvaluator`, `JsonSchemaEvaluator`, `LatencyEvaluator`, `TokenCostEvaluator`, `CustomRuleEvaluator`). | `packages/evaluator-sdk/src/traject_evaluator_sdk/evaluators/` |
| **Polymorphism** | `EvaluationService.execute_evaluation_run()` instantiates `evaluator_cls(config=config)` and calls `await evaluator_instance.evaluate(trajectory, reference=reference)` identically across all 9 evaluator types without type-checking branches. | `apps/api/src/api/services/evaluation_service.py` (`BUILTIN_EVALUATORS[str(code_ref).lower()]`) |

```mermaid
classDiagram
    class BaseEvaluator {
        <<abstract>>
        +dict config
        +evaluate(trajectory, reference, context)* EvaluationResultSchema
    }
    class EvaluationService {
        +execute_evaluation_run(run_id, ...)
    }
    class EvaluationResultSchema {
        +ResultStatus status
        +float score
        +list evidence
        +dict metadata
    }
    class TrajectoryEvaluator { +evaluate(...) }
    class ExactMatchEvaluator { +evaluate(...) }
    class SafetyPolicyEvaluator { +evaluate(...) }
    class ToolCorrectnessEvaluator { +evaluate(...) }
    class LLMJudgeEvaluator { +evaluate(...) }
    class JsonSchemaEvaluator { +evaluate(...) }
    class LatencyEvaluator { +evaluate(...) }
    class TokenCostEvaluator { +evaluate(...) }
    class CustomRuleEvaluator { +evaluate(...) }

    BaseEvaluator <|-- TrajectoryEvaluator
    BaseEvaluator <|-- ExactMatchEvaluator
    BaseEvaluator <|-- SafetyPolicyEvaluator
    BaseEvaluator <|-- ToolCorrectnessEvaluator
    BaseEvaluator <|-- LLMJudgeEvaluator
    BaseEvaluator <|-- JsonSchemaEvaluator
    BaseEvaluator <|-- LatencyEvaluator
    BaseEvaluator <|-- TokenCostEvaluator
    BaseEvaluator <|-- CustomRuleEvaluator
    EvaluationService ..> BaseEvaluator : "resolves via BUILTIN_EVALUATORS"
    BaseEvaluator ..> EvaluationResultSchema : "returns"
```

---

## 2. SOLID Principles in Traject

| Principle | Meaning | Where Used in Traject |
| :--- | :--- | :--- |
| **S — Single Responsibility (SRP)** | Each module/service owns one cohesive concern. | `TraceService` (ingestion/ClickHouse), `DatasetService` (versioning/labels), `EvaluationService` (run execution), `RegressionService` (SPC/Wilcoxon/alerts), `NotificationService` (webhooks), `StorageService` (MinIO artifacts), plus pure domain packages (`traject_trajectory`, `traject_evaluator_sdk`, `traject_regression`). |
| **O — Open/Closed (OCP)** | Open for extension, closed for modification. | Adding a new evaluator only requires subclassing `BaseEvaluator` and adding one entry to `BUILTIN_EVALUATORS` (`evaluators/__init__.py`); `EvaluationService` needs zero `if/elif` edits. Adding a matching mode extends `MatchMode` in `matcher.py`. |
| **L — Liskov Substitution (LSP)** | Subtypes can replace their base type without breaking callers. | Any `BaseEvaluator` subclass accepts `(config=...)` and returns `EvaluationResultSchema` (`score`, `status`, `evidence`, `metadata`), so deterministic and LLM evaluators are freely interchangeable in weighted composite runs. |
| **I — Interface Segregation (ISP)** | Clients should not depend on methods/routes they do not use. | FastAPI routers are split by domain (`traces.py`, `datasets.py`, `evaluations.py`, `regressions.py`, `health.py`), and auth dependencies are granular (`get_principal`, `require_engineer`, `verify_otlp_span_access` in `security.py`). |
| **D — Dependency Inversion (DIP)** | High-level policy depends on abstractions, not concrete details. | `EvaluationService` depends on the `BaseEvaluator` contract rather than concrete scorers. `RegressionService` depends on pure statistical functions (`evaluate_spc_rules`, `paired_comparison`, `decide_alert`) decoupled from PostgreSQL. The Next.js UI depends on `/api/v1/[...path]` rather than backend API keys. |

---

## 3. Software Design Patterns Used

| Pattern | Category | How & Where It Is Used |
| :--- | :--- | :--- |
| **Factory + Registry** | Creational | `BUILTIN_EVALUATORS` (`packages/evaluator-sdk/src/traject_evaluator_sdk/evaluators/__init__.py`) maps `code_ref` strings (`"trajectory_match"`, `"llm_judge"`, etc.) to evaluator classes. `EvaluationService` dynamically instantiates `evaluator_cls(config=config)` from stored `EvaluatorVersion` metadata. |
| **Singleton** | Creational | Shared module-level instances (`db_manager`, `trace_service`, `dataset_service`, `evaluation_service`, `regression_service`, `notification_service`, `storage_service`, `project_service`) manage connection pools and stateless service coordination across FastAPI and Worker. |
| **Strategy** | Behavioral | 1. **Trajectory Matching:** `MatchMode` (`EXACT`, `PARTIAL`, `SEMANTIC`, `CONSTRAINT`) selects matching algorithms in `packages/trajectory/src/traject_trajectory/matcher.py`.<br>2. **Perturbations:** `PerturbationType` selects seeded fault-injection strategies in `apps/reference-agent/src/reference_agent/perturbations.py`.<br>3. **Alert Rules:** `evaluate_spc_rules()` + `paired_comparison()` + `decide_alert()` combine Shewhart, Western Electric, EWMA, CUSUM, and Wilcoxon strategies in `packages/regression/src/traject_regression/spc.py`.<br>4. **Webhook Formatting:** `NotificationService._build_payload()` switches between Slack Block Kit (`_build_slack_body`) and generic JSON (`notification_service.py`). |
| **Adapter** | Structural | `parse_otlp_resource_spans()`, `normalize_span_to_event()`, and `span_to_clickhouse_record()` (`packages/trajectory/src/traject_trajectory/normalizer.py`) adapt external OTLP JSON and OTel GenAI span attributes into internal `CanonicalEvent` and `SpanRecord` schemas. `LLMJudgeEvaluator` (`llm_judge.py`) adapts OpenAI/Anthropic HTTP responses into `EvaluationResultSchema`. |
| **Proxy (Security Gateway)** | Structural | `apps/web/src/app/api/v1/[...path]/route.ts` acts as a server-side proxy: validates the HTTP-only session cookie (`/api/auth/session`), enforces HTTP method and path allowlists, and injects `X-API-Key` server-side so secrets never reach browser JS bundles. |
| **Facade (Service Layer)** | Structural | `RegressionService.analyze_and_report_run()` (`apps/api/src/api/services/regression_service.py`) provides one high-level entrypoint that orchestrates pooled baseline lookup (`pool_case_score_maps`), SPC, paired Wilcoxon, experimental attribution (`analyze_root_cause`), MinIO report upload, and webhook alerts. |
| **Producer-Consumer + DLQ** | Concurrency / Messaging | `EvaluationService` / `TraceService` enqueue jobs to Redis Streams (`REDIS_EVAL_STREAM_KEY`), and `apps/worker/src/worker/tasks/eval_tasks.py` consumes via a Redis consumer group with `XAUTOCLAIM` idle-threshold recovery, bounded retries, and dead-lettering (`traject:evals:dlq`). |
| **Chain of Responsibility** | Behavioral | FastAPI request pipeline chains `get_principal` (SHA-256 API key lookup) -> `require_engineer` (role hierarchy `OWNER > ADMIN > ENGINEER > VIEWER`) -> `verify_otlp_span_access()` (workspace ownership check on span attributes) in `apps/api/src/api/core/security.py`. |

---

## 4. UML Diagrams & System Flowcharts

### 4.1 UML Class Diagram — Service Layer & Infrastructure Managers

```mermaid
classDiagram
    class DatabaseManager {
        +pg_pool
        +ch_client
        +redis_client
        +connect()
        +close()
    }
    class Principal {
        +str role
        +list workspace_ids
        +accessible_workspace_ids()
    }
    class TraceService {
        +ingest_otlp(payload)
        +list_sessions(...)
        +get_session(session_id)
    }
    class DatasetService {
        +create_dataset(...)
        +create_version(...)
        +get_version_cases(version_id)
    }
    class EvaluationService {
        +create_evaluation_run(...)
        +execute_evaluation_run(run_id, ...)
        +get_run_results(run_id)
    }
    class RegressionService {
        +analyze_and_report_run(run_id)
        +get_report(run_id)
        +list_regressions(project_id)
    }
    class NotificationService {
        +dispatch_alert(event)
        -_build_payload(...)
        -_build_slack_body(...)
    }
    class StorageService {
        +upload_artifact(key, data)
        +download_artifact(key)
    }

    TraceService --> DatabaseManager : uses
    DatasetService --> DatabaseManager : uses
    EvaluationService --> DatabaseManager : uses
    EvaluationService --> TraceService : resolves trajectories
    EvaluationService --> DatasetService : loads cases
    RegressionService --> DatabaseManager : uses
    RegressionService --> EvaluationService : reads run scores
    RegressionService --> StorageService : stores MD & CSV reports
    RegressionService --> NotificationService : sends regression alerts
```

### 4.2 UML Entity-Relationship Diagram (Core Data Model)

```mermaid
erDiagram
    PROJECT ||--o{ AGENT_VERSION : "tracks"
    PROJECT ||--o{ DATASET : "owns"
    PROJECT ||--o{ EVALUATION_RUN : "runs"
    PROJECT ||--o{ REGRESSION_EVENT : "monitors"
    DATASET ||--o{ DATASET_VERSION : "versions"
    DATASET_VERSION ||--o{ DATASET_CASE : "contains"
    AGENT_VERSION ||--o{ SESSION : "produces"
    EVALUATION_RUN ||--o{ EVALUATION_RESULT : "records"
    DATASET_CASE ||--o{ EVALUATION_RESULT : "evaluated_by"
    SESSION ||--o{ EVALUATION_RESULT : "scored_in"
    EVALUATION_RUN ||--o{ REGRESSION_EVENT : "triggers"
```

### 4.3 UML Sequence Diagram — Trace Ingestion to Regression Report

```mermaid
sequenceDiagram
    autonumber
    participant Agent as "Reference Agent / SDK"
    participant OTel as "OTel Collector"
    participant API as "FastAPI (TraceService)"
    participant Stores as "PostgreSQL + ClickHouse"
    participant Redis as "Redis Streams"
    participant Worker as "Eval Worker (eval_tasks.py)"
    participant Eval as "EvaluationService"
    participant Reg as "RegressionService"
    participant Out as "MinIO + Webhooks"
    participant Web as "Next.js Proxy + Dashboard"

    Agent->>OTel: "POST /v1/traces (OTLP spans)"
    OTel->>API: "Forward spans"
    API->>Stores: "Store raw spans (ClickHouse) + session metadata (Postgres)"
    Web->>API: "POST /api/v1/evaluation-runs"
    API->>Redis: "XADD eval job (traject:evals)"
    Worker->>Redis: "XREADGROUP / XAUTOCLAIM"
    Worker->>Eval: "execute_evaluation_run(run_id)"
    Eval->>Stores: "Load dataset cases + reconstruct session trajectories"
    Eval->>Eval: "Run BUILTIN_EVALUATORS polymorphically"
    Eval->>Stores: "Persist EvaluationResult rows & overall_score"
    Worker->>Reg: "analyze_and_report_run(run_id)"
    Reg->>Reg: "Pool baselines + SPC + Wilcoxon + rule-based RCA"
    Reg->>Out: "Upload MD/CSV report (MinIO) + fire webhook if regressed"
    Web->>API: "GET /api/v1/reports/{run_id} (JSON or CSV)"
    API-->>Web: "Return report & regression evidence"
```

### 4.4 UML State Diagram — Evaluation Run & Result Lifecycle

```mermaid
stateDiagram-v2
    [*] --> PENDING : "Run created & queued to Redis"
    PENDING --> RUNNING : "Worker picks up job"
    RUNNING --> COMPLETED : "All cases evaluated (score or null if all skipped/errored)"
    RUNNING --> FAILED : "Unhandled worker/evaluator exception"
    COMPLETED --> [*]
    FAILED --> [*]

    state "Per-Case ResultStatus" as CaseOutcome {
        [*] --> PASSED : "score >= pass threshold"
        [*] --> FAILED_CASE : "score < pass threshold"
        [*] --> SKIPPED : "no_matching_session"
        [*] --> ERROR : "invalid config or evaluator error"
    }
```

### 4.5 Flowchart — Regression Detection & Alert Decision Flow

```mermaid
flowchart TD
    Start["Evaluation Run COMPLETED"] --> Pool["Pool up to 10 prior healthy baseline runs"]
    Pool --> CheckBase{"Baseline runs available?"}
    CheckBase -- No --> InfoOnly["Skip regression check (INFO)"]
    CheckBase -- Yes --> Stats["Run SPC rules (Shewhart 3-sigma, Western Electric, EWMA, CUSUM)"]
    Stats --> Paired["Run paired Wilcoxon / Welch t-test & Cliff delta"]
    Paired --> Decide{"decide_alert(): statistically & practically significant?"}
    Decide -- No --> Healthy["No regression (INFO)"]
    Decide -- Yes --> RCA["Run rule-based RCA (prompt_drift, model_drift, tool_shift, retrieval_drift)"]
    RCA --> Persist["Persist RegressionEvent + upload MD/CSV report to MinIO"]
    Persist --> Notify["Dispatch outbound webhook (Slack / JSON)"]
```

### 4.6 Flowchart — Security & Next.js Proxy Request Flow

```mermaid
flowchart LR
    Browser["Browser UI"] -->|"1. POST /api/auth/session (passcode)"| AuthRoute["Next.js Auth Route"]
    AuthRoute -->|"2. Sets HTTP-only session cookie"| Browser
    Browser -->|"3. Request /api/v1/..."| Proxy["Next.js Proxy (/api/v1/[...path])"]
    Proxy -->|"4. Check cookie + method/path allowlist"| Allow{"Allowed?"}
    Allow -- No --> Reject["401 / 403 / 405"]
    Allow -- Yes --> Inject["Inject X-API-Key server-side"]
    Inject --> FastAPI["FastAPI get_principal (SHA-256 key lookup)"]
    FastAPI --> RBAC["require_engineer / verify_otlp_span_access"]
    RBAC --> Handler["Domain Router Handler"]
```

---

## 5. Quick Viva Talking Points (How to Explain This in 30 Seconds)

- **If asked "Show me OOP in your project":** Point to `BaseEvaluator(ABC)` (`base.py`), the 9 subclasses in `evaluators/`, and polymorphic dispatch via `BUILTIN_EVALUATORS` in `EvaluationService`.
- **If asked "Show me SOLID":** Point to `BUILTIN_EVALUATORS` for **OCP**, `BaseEvaluator` for **LSP/DIP**, and the separate domain services (`TraceService`, `EvaluationService`, `RegressionService`) for **SRP**.
- **If asked "Name 3 GoF patterns you used":** **Factory/Registry** (`BUILTIN_EVALUATORS`), **Strategy** (`MatchMode` in `matcher.py` and `PerturbationType` in `perturbations.py`), **Adapter** (`normalizer.py` OTLP -> `CanonicalEvent`), and **Proxy** (`apps/web/src/app/api/v1/[...path]/route.ts`).
