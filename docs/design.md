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
    class TrajectoryEvaluator { +evaluate(...) }
    class ToolCorrectnessEvaluator { +evaluate(...) }
    class LLMJudgeEvaluator { +evaluate(...) }
    class JsonSchemaEvaluator { +evaluate(...) }
    class SafetyPolicyEvaluator { +evaluate(...) }

    BaseEvaluator <|-- TrajectoryEvaluator
    BaseEvaluator <|-- ToolCorrectnessEvaluator
    BaseEvaluator <|-- LLMJudgeEvaluator
    BaseEvaluator <|-- JsonSchemaEvaluator
    BaseEvaluator <|-- SafetyPolicyEvaluator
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

## 4. Quick Viva Talking Points (How to Explain This in 30 Seconds)

- **If asked "Show me OOP in your project":** Point to `BaseEvaluator(ABC)` (`base.py`), the 9 subclasses in `evaluators/`, and polymorphic dispatch via `BUILTIN_EVALUATORS` in `EvaluationService`.
- **If asked "Show me SOLID":** Point to `BUILTIN_EVALUATORS` for **OCP**, `BaseEvaluator` for **LSP/DIP**, and the separate domain services (`TraceService`, `EvaluationService`, `RegressionService`) for **SRP**.
- **If asked "Name 3 GoF patterns you used":** **Factory/Registry** (`BUILTIN_EVALUATORS`), **Strategy** (`MatchMode` in `matcher.py` and `PerturbationType` in `perturbations.py`), **Adapter** (`normalizer.py` OTLP -> `CanonicalEvent`), and **Proxy** (`apps/web/src/app/api/v1/[...path]/route.ts`).
