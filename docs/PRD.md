Product Requirements Document (PRD) 

## **Agent Evaluation-as-a-Service Platform** 

Engineering specification • Version 1.0 • 27 August 2026 

# **1. Executive Summary** 

The Agent Evaluation-as-a-Service Platform is a deployable service for continuously evaluating LLM-agent behaviour from OpenTelemetry traces generated during real production execution. It avoids replaying agents or mocking external dependencies by treating traces as the evaluation artifact. The platform normalizes traces into agent sessions and trajectories, matches them against versioned human-labelled golden datasets, executes deterministic and LLM-as-judge evaluators, aggregates scores, and detects regressions using statistical process control. 

# **2. Problem & Opportunity** 

Production agent quality is difficult to monitor because final-answer metrics hide intermediate failures, replay-based evaluation is brittle, and teams lack a continuous quality signal tied to deployed versions. 

|Painpoint|Impact|Platform response|
|---|---|---|
|Regressions discovered after<br>incidents|Late detection and expensive<br>debugging|Continuous scoring and SPC-<br>based regression alerts<br>|
|Replay/mocking is brittle|External APIs, state and tools<br>change|Evaluate emitted traces ofline|
|Final output hides trajectory<br>failures|Wrong tool calls can still yield a<br>correct answer|Trajectory-aware matching and<br>scoring|
|Evaluator logic is fragmented|Hard to compare releases|Versioned evaluator<br>confgurations and datasets|
|Human review does not scale|Slow, inconsistent feedback|LLM-as-judge plus deterministic<br>evaluators, with human-labelled<br>gold data|



# **3. Goals** 

- Evaluate agent sessions directly from OpenTelemetry traces without re-execution. 

- Represent and compare full agent trajectories, including LLM calls, tool calls, errors, latency and token/cost metadata. 

- Support versioned golden datasets containing expected outputs and/or expected tool-call trajectories. 

- Provide a pluggable evaluator framework with deterministic metrics and LLM-as-judge. 

- Track quality over time and detect statistically significant regressions. 

- Expose a REST API and dashboard for ingestion, evaluation runs, trends, session drill-down and reports. 

- Produce a reproducible benchmark and regression report suitable for academic/project validation. 

- Remain deployable locally and in a cloud environment using containers. 

# **4. Non-Goals (v1)** 

- Online request blocking or real-time agent guardrails. 

- Automatic retraining or prompt optimization. 

- Full distributed tracing backend replacement. 

- Perfect semantic reconstruction of hidden internal agent state not present in traces. 

- Supporting every tracing format; OpenTelemetry is the canonical input. 

# **5. Target Users** 

|Persona|Need|Primaryworkfow|
|---|---|---|
|Agent/ML Engineer|Know whether a new<br>model/prompt is better|Compare evaluation runs and<br>inspect failed sessions|
|Platform/SRE Engineer|Detect production quality<br>degradation|Monitor score trends and<br>regression alerts|
|Researcher|Run controlled comparisons|Version datasets/evaluators and<br>export benchmark results|
|Engineering Manager|Understand release quality|Review high-level regression<br>reports|



# **6. Core User Stories** 

- As an engineer, I can ingest OTLP traces and see sessions grouped by trace/run. 

- I can define a golden dataset with expected answers and expected tool-call sequences. 

- I can run an evaluation against a selected dataset and evaluator configuration. 

- I can compare two agent versions and identify statistically significant regressions. 

- I can drill from an aggregate score into a session, span, tool call and evaluator explanation. 

- I can configure an LLM judge with a rubric and structured output schema. 

- I can export an evaluation report as JSON/CSV. 

- I can reproduce an evaluation run later using immutable dataset/evaluator versions. 

# **7. Functional Requirements** 

|ID|Requirement|Acceptance direction|
|---|---|---|
|FR-01|Trace ingestion|Accept OpenTelemetry OTLP<br>traces; validate, persist and<br>expose ingestion status.|
|FR-02|Normalization|Convert spans into a canonical<br>session/trajectoryrepresentation.|
|FR-03|Session reconstruction|Order spans using parent-child<br>relationships and timestamps;<br>preserve raw trace identifers.|
|FR-04|Golden datasets|Create, update, version and query<br>human-labelled examples.|
|FR-05|Trajectory matching|Compare observed<br>tool/LLM/action sequences to<br>expected trajectories with<br>confgurable strictness.|
|FR-06|Deterministic evaluators|Support exact match,|



|||JSON/schema validity, tool-call<br>validity/order, latency, token/cost<br>and custom rule evaluators.|
|---|---|---|
|FR-07|LLM judge|Run rubric-based structured<br>judgement against selected trace<br>felds and reference labels.|
|FR-08|Evaluation runs|Create immutable runs tied to<br>agent version, dataset version and<br>evaluator confguration.|
|FR-09|Aggregation|Calculate per-session, per-<br>dataset and run-level metrics,<br>distributions and confdence<br>intervals.|
|FR-10|Regression detection|Compare baseline and candidate<br>runs using thresholds plus<br>statisticalprocess control.|
|FR-11|Dashboard|Show score trends, run<br>comparison, regression alerts and<br>session drill-down.|
|FR-12|Reporting|Generate machine-readable<br>regression summaries and<br>benchmark exports.|
|FR-13|RBAC|Separate workspace/project<br>resources and roles.|
|FR-14|Auditability|Record dataset/evaluator/run<br>versions and evaluation<br>decisions.|



# **8. Proposed Evaluation Model** 

A session is represented as an ordered trajectory of events. Each event may be an LLM generation, tool invocation/result, retrieval operation, agent decision marker, error, or metadata event. 

Recommended v1 composite score: 

Overall = w_answer·AnswerQuality + w_traj·TrajectoryQuality + w_tool·ToolCorrectness + w_schema·Validity + w_latency·Efficiency 

Weights must be configuration, not hard-coded. Every component score and judge rationale should remain visible so a composite score never hides the cause of failure. 

# **9. Golden Dataset Schema** 

|Field|Purpose|
|---|---|
|dataset_id/version|Immutable dataset identityand version<br>|
|case_id|Stable evaluation case identifer|
|input|User/task input|
|expected_output|Reference answer or acceptable answer criteria|
|expected_trajectory|Optional expected tool/action sequence|
|constraints|Tool,schema, policyor formattingconstraints|



|metadata|Domain,dificulty,tags,source|
|---|---|
|labels|Humanqualitylabels and annotator metadata|



# **10. Evaluator Framework** 

- Evaluator interface: evaluate(session, reference, config) -> score, status, evidence. 

- Deterministic evaluators must be pure/reproducible where possible. 

- LLM judges must use structured output, explicit rubric, model/version metadata and temperature policy. 

- Every evaluator emits evidence pointers to trace spans/fields used for the decision. 

- Evaluator versions are immutable once referenced by an evaluation run. 

- Support weighted composition and minimum-gate rules, e.g. invalid tool call => session fails regardless of answer score. 

# **11. Regression Detection** 

Use two layers: practical thresholds and statistical detection. Thresholds catch large obvious changes; SPC catches sustained or distributional drift. 

- Track mean, median, p10/p90/p95, pass rate and failure categories. 

- Use baseline windows or baseline evaluation runs. 

- Use control charts for stable metrics; for bounded pass rates use proportion-based monitoring. 

- Flag regressions only when a rule is violated and minimum sample-size requirements are satisfied. 

- Report effect size and confidence interval alongside p-values; statistical significance alone is insufficient. 

- Separate evaluator noise from genuine change by storing evaluator/model versions. 

# **12. REST API v1** 

|Endpoint|Purpose|
|---|---|
|POST /api/v1/traces/otlp|Ingest OTLPpayloads|
|GET /api/v1/sessions|List normalized sessions|
|GET /api/v1/sessions/{id}|Session and trajectorydrill-down|
|POST /api/v1/datasets|Create dataset|
|POST /api/v1/datasets/{id}/versions|Create immutable version<br>|
|POST /api/v1/evaluators|Register evaluator confg|
|POST /api/v1/runs|Create evaluation run|
|GET /api/v1/runs/{id}|Run status and results|
|GET /api/v1/runs/{id}/sessions|Per-session results|
|POST /api/v1/comparisons|Compare baseline/candidate|
|GET /api/v1/regressions|List detected regressions|
|GET /api/v1/reports/{id}|Retrieve report|



# **13. Dashboard Requirements** 

- Overview: current quality, previous-period delta, active regressions, run health. 

- Trend view: score and component metrics over time with baseline/control limits. 

- Run comparison: candidate vs baseline by metric, category and confidence interval. 

- Session explorer: trace timeline, LLM inputs/outputs, tool calls/results, errors, scores and judge evidence. 

- Dataset/evaluator pages: versions, configuration and lineage. 

- Regression report: affected metric, magnitude, confidence, affected cases and likely failure categories. 

# **14. Non-Functional Requirements** 

|Area|v1 target|
|---|---|
|Reliability|Idempotent ingestion and run creation; retry-safe<br>workers|
|Performance|Interactive dashboard queries <2s for normal<br>workloads;async evaluation for large runs|
|Scalability|Separate ingestion, queryand evaluation workloads|
|Security|API auth, workspace isolation, encrypted secrets,<br>leastprivilege|
|Observability|OpenTelemetry metrics/logs/traces for the platform<br>itself|
|Reproducibility|Immutable versions and recorded model/evaluator<br>confguration|
|Deployability|Docker Compose for local; Kubernetes-compatible<br>services for scale<br>|
|Data retention|Confgurable per workspace; raw trace retention<br>separated from derived metrics|



# **15. MVP Scope** 

- OTLP ingestion + canonical trace normalization 

- PostgreSQL metadata + ClickHouse analytical trace storage 

- One deterministic evaluator family 

- One LLM-as-judge evaluator 

- Golden dataset import/versioning 

- Trajectory matching 

- Evaluation worker queue 

- Baseline/candidate comparison 

- Basic SPC regression detector 

- Dashboard with trend + session drill-down 

- Benchmark corpus and automated report 

# **16. Milestones** 

|Phase|Deliverables|
|---|---|
|1. Foundation|Repo, Docker Compose, schemas, auth, CI, local<br>observability|
|2. Trace pipeline|OTLP ingestion, normalization, storage, session<br>explorer API|
|3. Evaluation core|Dataset versioning, trajectory matcher, evaluator<br>SDK|
|4. Judge & runs|LLMjudge,async run engine,aggregation|
|5. Regression|SPC,baseline/candidate comparison,reports|



|6. Dashboard|Trends,drill-down,dataset/evaluator management|
|---|---|
|7. Benchmark|Curated corpus, ablations, validation, performance<br>tests|
|8. Hardening|Security, failure handling, docs, deployment and<br>demo|



# **17. Success Metrics** 

- ≥95% of valid benchmark traces are reconstructed into correct session trajectories. 

- Evaluation run reproducibility: identical immutable inputs/config produce identical deterministic scores. 

- Regression detector catches seeded benchmark regressions at a documented false-positive rate. 

- Dashboard makes failed sessions traceable from aggregate metric to evidence. 

- End-to-end benchmark run can be reproduced from a clean deployment using documented commands. 

# **18. Risks & Mitigations** 

|Risk|Mitigation|
|---|---|
|LLM judge inconsistency|Structured rubric, repeated calibration, judge<br>versioning,deterministic checks|
|Trace incompleteness|Explicit missing-data states; never silently infer<br>unavailable events<br>|
|SPC false positives|Minimum sample sizes, stable baseline, efect-size<br>reporting|
|Storagegrowth|Columnar storage,TTL,sampling/aggregation tiers<br>|
|Trajectorymatchingtoo strict|Confgurable exact/semantic/partial matching|
|Vendor/model changes|Record provider/model/version and isolate judge<br>confguration|



# **19. Analysis Addendum — Recommended Additions (v1.1)** 

The following gaps were identified on review of the PRD and System Design together. They are additive and do not change existing FR-01 to FR-14 or the MVP philosophy; they close real gaps for a project that must be demoable and buildable in a bounded timeframe. 

**FR-15 — Reference/Demo Agent —** The current scope assumes OTLP traces already exist. For local development, testing and the benchmark corpus, ship a small instrumented sample agent (OpenAI/Anthropic function-calling agent, OTel SDK instrumented) that performs a handful of toy tasks (web search stub, calculator, retrieval). Without this, there is no trace source until a real production agent is integrated, which blocks every other milestone. 

**FR-16 — Regression Notifications —** Add outbound alerting (Slack webhook and generic webhook, email optional) triggered by the Regression Engine. SRE/platform personas in section 5 need to be notified, not just shown a dashboard they must remember to check. 

**FR-17 — Built-in Safety/Prompt-Injection Evaluator —** Add one more deterministic evaluator family: detection of prompt-injection markers, disallowed tool calls, or policy-constraint violations sourced from 

trace tool arguments/results. This is a natural deterministic evaluator per FR-06 and strengthens the platform's relevance to production reliability, not just answer quality. 

**Scope note — Local-first storage path —** ClickHouse is the right analytical store at scale, but it adds real setup cost for an early build. Consider DuckDB (embedded, zero-ops) as the Trace Store for local/dev/demo mode, with ClickHouse as the documented production/scale path. This can cut the Docker Compose footprint for early milestones and de-risk Phase 1-2 without abandoning the target architecture. 

**Scope note — Defer multi-tenancy hardening —** FR-13 (RBAC) and full Kubernetes deployment are correctly listed, but are best treated as Phase 8 stretch goals rather than Phase 1 blockers. Recommend a singleworkspace, API-key-auth mode for MVP milestones 1-6, with RBAC/OIDC and Kubernetes manifests completed in the Hardening phase as already scoped. 

# **20. Update — Reconciled with System Design v1.2** 

**Superseded —** The DuckDB-first local storage suggestion in section 19 is superseded by System Design section 24.8. ClickHouse remains the default Trace Store from Phase 1 as originally scoped; DuckDB is now documented only as a fallback if ClickHouse setup proves to be a measured blocker. 

**Traceability — FR-13 (RBAC) —** Concretely implemented by the identity schema in System Design section 24.3: users and workspace_members carry OWNER/ADMIN/ENGINEER/VIEWER roles, scoped per workspace/project as required. 

**Traceability — FR-14 (Auditability) —** Concretely implemented by the versioned agent_versions/dataset_versions/evaluator_versions tables plus the evaluation_evidence table in System Design section 24.3 — every evaluation decision is traceable to the exact versions and mismatch evidence that produced it. 

