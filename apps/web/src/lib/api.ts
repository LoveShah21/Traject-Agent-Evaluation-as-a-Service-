const rawApiBase = (process.env.NEXT_PUBLIC_API_URL || "/api/v1").replace(/\/+$/, "");
const API_BASE_URL = rawApiBase.endsWith("/api/v1") ? rawApiBase : `${rawApiBase}/api/v1`;

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  // Authentication is attached server-side by /api/v1/[...path]/route.ts so no API key is bundled into client JS.
  return { ...extra };
}

export interface ProjectRecord {
  id: string;
  workspace_id: string;
  name: string;
  slug: string;
  description?: string;
}

export interface AgentRecord {
  id: string;
  project_id: string;
  name: string;
  description?: string;
}

export interface AgentVersionRecord {
  id: string;
  agent_id: string;
  version: string;
  model_provider?: string;
  model_name?: string;
  prompt_hash?: string;
}

export interface TraceRecord {
  id: string;
  trace_id: string;
  project_id: string;
  agent_version_id: string;
  session_id?: string;
  start_time: string;
  end_time: string;
  status: string;
  span_count: number;
  is_complete: boolean;
}

export interface TrajectoryEventRecord {
  event_id: string;
  span_id: string;
  parent_span_id?: string;
  event_type: string;
  name: string;
  tool_name?: string;
  arguments?: unknown;
  result?: string | number | boolean | Record<string, unknown> | unknown[] | null;
  error?: string;
  timestamp: string;
  latency_ms?: number;
  tokens_in?: number;
  tokens_out?: number;
  metadata: Record<string, unknown>;
}

export interface SessionRecord {
  id: string;
  project_id: string;
  trace_id: string;
  agent_version_id: string;
  trajectory_hash: string | null;
  status: string;
  started_at: string;
  ended_at: string;
  trajectory?: {
    trace_id: string;
    is_complete: boolean;
    events: TrajectoryEventRecord[];
    trajectory_hash: string;
    total_spans: number;
  };
}

export interface EvaluationRunRecord {
  id: string;
  project_id: string;
  dataset_version_id: string;
  agent_version_id: string;
  name: string;
  trigger: string;
  run_type?: string;
  status: string;
  overall_score?: number | null;
  is_regression: boolean;
  started_at?: string;
  completed_at?: string;
  created_at?: string;
}

export interface EvidenceRecord {
  id?: string;
  evidence_type: string;
  span_id?: string;
  field_path?: string;
  expected_value?: unknown;
  actual_value?: unknown;
  message: string;
}

export interface RegressionEventRecord {
  id: string;
  project_id: string;
  evaluation_run_id: string;
  baseline_run_id?: string;
  regression_type: string;
  severity: "CRITICAL" | "HIGH" | "MEDIUM" | "LOW" | "WARNING" | "INFO";
  baseline_score?: number | null;
  current_score: number;
  score_delta: number;
  p_value?: number | null;
  effect_size?: number | null;
  detection_method?: string;
  message?: string;
  root_cause_analysis: {
    primary_cause: string;
    attribution: {
      prompt_drift: number;
      model_drift: number;
      tool_shift: number;
      retrieval_drift: number;
    };
    summary: string;
    findings: string[];
    suggested_actions: string[];
  };
  acknowledged: boolean;
  created_at: string;
}

export interface DatasetRecord {
  id: string;
  project_id: string;
  name: string;
  description?: string;
}

export interface DatasetVersionRecord {
  id: string;
  dataset_id: string;
  version: number;
  description?: string;
  manifest_hash: string;
  case_count?: number;
  created_at?: string;
}

export interface DatasetCaseRecord {
  id: string;
  case_key: string;
  input: string;
  expected_output?: string;
  expected_trajectory?: Array<{ tool: string; args?: Record<string, unknown> }>;
  constraints: Record<string, unknown>;
  labels?: Record<string, unknown>;
  annotator_metadata?: Record<string, unknown>;
}

export interface EvaluatorVersionRecord {
  id: string;
  evaluator_id: string;
  version: number;
  code_ref?: string;
  config_hash?: string;
  model_provider?: string;
  model_name?: string;
}

export interface EvaluatorRecord {
  id: string;
  project_id: string;
  name: string;
  description?: string;
  evaluator_type: string;
  is_builtin: boolean;
  versions: EvaluatorVersionRecord[];
}

export interface ScoreHistoryPoint {
  run_id: string;
  name: string;
  agent_version_id: string;
  dataset_version_id: string;
  overall_score: number;
  is_regression: boolean;
  created_at: string;
  completed_at?: string | null;
  ucl: number;
  lcl: number;
  center_line: number;
  mean: number;
}

export interface ScoreHistoryResponse {
  points: ScoreHistoryPoint[];
  count: number;
  spc: {
    mean: number;
    std_dev: number;
    ucl: number;
    lcl: number;
    center_line: number;
    sample_size: number;
  };
}

export interface CaseDiffRecord {
  case_key: string;
  baseline_score: number | null;
  candidate_score: number | null;
  score_delta: number | null;
  evidence: EvidenceRecord[];
}

export interface ComparisonResponse {
  baseline_run: EvaluationRunRecord;
  candidate_run: EvaluationRunRecord;
  comparison: {
    metric_name: string;
    mean_delta: number;
    median_delta: number;
    pass_rate_delta: number;
    effect_size: number | null;
    p_value: number | null;
    is_statistically_significant: boolean;
    is_practically_significant: boolean;
    mean_delta_ci?: { lower: number; upper: number } | null;
  };
  case_diffs: CaseDiffRecord[];
}

function coerceNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

export const api = {
  async getProjects(): Promise<ProjectRecord[]> {
    const res = await fetch(`${API_BASE_URL}/projects`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch projects (${res.status})`);
    const data = await res.json();
    return data.projects || [];
  },

  async getAgents(projectId: string): Promise<AgentRecord[]> {
    const res = await fetch(`${API_BASE_URL}/projects/${projectId}/agents`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch agents (${res.status})`);
    const data = await res.json();
    return data.agents || [];
  },

  async getAgentVersions(agentId: string): Promise<AgentVersionRecord[]> {
    const res = await fetch(`${API_BASE_URL}/agents/${agentId}/versions`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch agent versions (${res.status})`);
    const data = await res.json();
    return data.versions || [];
  },

  async getTraces(projectId?: string, agentVersionId?: string): Promise<TraceRecord[]> {
    const params = new URLSearchParams();
    if (projectId) params.set("project_id", projectId);
    if (agentVersionId) params.set("agent_version_id", agentVersionId);
    const qs = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${API_BASE_URL}/traces${qs}`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch traces (${res.status})`);
    const data = await res.json();
    return data.traces || [];
  },

  async getSessions(projectId?: string, agentVersionId?: string): Promise<SessionRecord[]> {
    const params = new URLSearchParams();
    if (projectId) params.set("project_id", projectId);
    if (agentVersionId) params.set("agent_version_id", agentVersionId);
    const qs = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${API_BASE_URL}/sessions${qs}`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch sessions (${res.status})`);
    const data = await res.json();
    return data.sessions || [];
  },

  async getSession(id: string): Promise<SessionRecord | null> {
    const res = await fetch(`${API_BASE_URL}/sessions/${id}`, { headers: authHeaders() });
    if (res.status === 404) return null;
    if (!res.ok) throw new Error(`Failed to fetch session (${res.status})`);
    const data = await res.json();
    const sess = data.session || data;
    return {
      ...sess,
      trajectory: data.trajectory || sess.trajectory,
    };
  },

  async getEvaluationRuns(projectId?: string, agentVersionId?: string): Promise<EvaluationRunRecord[]> {
    const params = new URLSearchParams();
    if (projectId) params.set("project_id", projectId);
    if (agentVersionId) params.set("agent_version_id", agentVersionId);
    const qs = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${API_BASE_URL}/evaluation-runs${qs}`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch runs (${res.status})`);
    const data = await res.json();
    return (data.runs || []).map((r: EvaluationRunRecord) => ({
      ...r,
      overall_score: coerceNumber(r.overall_score),
    }));
  },

  async getEvaluationRun(runId: string): Promise<EvaluationRunRecord> {
    const res = await fetch(`${API_BASE_URL}/evaluation-runs/${runId}`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch run (${res.status})`);
    const r = await res.json();
    return { ...r, overall_score: coerceNumber(r.overall_score) };
  },

  async triggerEvaluationRun(payload: {
    project_id: string;
    dataset_version_id: string;
    agent_version_id: string;
    name?: string;
    run_type?: string;
    baseline_run_id?: string;
    evaluators: Array<{ evaluator_version_id: string; code_ref?: string; weight: number }>;
  }): Promise<EvaluationRunRecord> {
    const res = await fetch(`${API_BASE_URL}/evaluation-runs`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(payload),
    });
    if (!res.ok) throw new Error(`Failed to trigger evaluation run (${res.status})`);
    const r = await res.json();
    return { ...r, overall_score: coerceNumber(r.overall_score) };
  },

  async compareRuns(baselineRunId: string, candidateRunId: string): Promise<ComparisonResponse> {
    const res = await fetch(`${API_BASE_URL}/comparisons`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({
        baseline_run_id: baselineRunId,
        candidate_run_id: candidateRunId,
      }),
    });
    if (!res.ok) throw new Error(`Failed to compare runs (${res.status})`);
    return await res.json();
  },

  async getRegressions(projectId?: string): Promise<RegressionEventRecord[]> {
    const qs = projectId ? `?project_id=${projectId}` : "";
    const res = await fetch(`${API_BASE_URL}/regressions${qs}`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch regressions (${res.status})`);
    const data = await res.json();
    return (data.regressions || []).map((r: RegressionEventRecord) => ({
      ...r,
      baseline_score: coerceNumber(r.baseline_score),
      current_score: coerceNumber(r.current_score) ?? 0,
      score_delta: coerceNumber(r.score_delta) ?? 0,
      p_value: coerceNumber(r.p_value),
      effect_size: coerceNumber(r.effect_size),
    }));
  },

  async acknowledgeRegression(id: string): Promise<boolean> {
    const res = await fetch(`${API_BASE_URL}/regressions/${id}/acknowledge`, {
      method: "POST",
      headers: authHeaders(),
    });
    return res.ok;
  },

  async getScoreHistory(projectId?: string, agentVersionId?: string): Promise<ScoreHistoryResponse> {
    const params = new URLSearchParams();
    if (projectId) params.set("project_id", projectId);
    if (agentVersionId) params.set("agent_version_id", agentVersionId);
    const qs = params.toString() ? `?${params.toString()}` : "";
    const res = await fetch(`${API_BASE_URL}/score-history${qs}`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch score history (${res.status})`);
    return await res.json();
  },

  async getDatasets(projectId?: string): Promise<DatasetRecord[]> {
    const qs = projectId ? `?project_id=${projectId}` : "";
    const res = await fetch(`${API_BASE_URL}/datasets${qs}`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch datasets (${res.status})`);
    const data = await res.json();
    return data.datasets || [];
  },

  async createDataset(projectId: string, name: string, description?: string): Promise<DatasetRecord> {
    const res = await fetch(`${API_BASE_URL}/datasets`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ project_id: projectId, name, description }),
    });
    if (!res.ok) throw new Error(`Failed to create dataset (${res.status})`);
    return await res.json();
  },

  async getDatasetVersions(datasetId: string): Promise<DatasetVersionRecord[]> {
    const res = await fetch(`${API_BASE_URL}/datasets/${datasetId}/versions`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch dataset versions (${res.status})`);
    const data = await res.json();
    return data.versions || [];
  },

  async createDatasetVersion(
    datasetId: string,
    version: number,
    cases: Array<{
      case_key: string;
      input: string;
      expected_output?: string;
      expected_trajectory?: Array<{ tool: string; args?: Record<string, unknown> }>;
      constraints?: Record<string, unknown>;
    }>,
    description?: string,
  ): Promise<DatasetVersionRecord> {
    const res = await fetch(`${API_BASE_URL}/datasets/${datasetId}/versions`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ version, description, cases }),
    });
    if (!res.ok) throw new Error(`Failed to create dataset version (${res.status})`);
    return await res.json();
  },

  async getDatasetVersionCases(versionId: string): Promise<DatasetCaseRecord[]> {
    const res = await fetch(`${API_BASE_URL}/dataset-versions/${versionId}/cases`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch dataset cases (${res.status})`);
    const data = await res.json();
    return data.cases || [];
  },

  async updateDatasetCaseLabels(
    versionId: string,
    caseId: string,
    labels: Record<string, unknown>,
    annotatorMetadata: Record<string, unknown>,
  ): Promise<DatasetCaseRecord> {
    const res = await fetch(`${API_BASE_URL}/dataset-versions/${versionId}/cases/${caseId}`, {
      method: "PATCH",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ labels, annotator_metadata: annotatorMetadata }),
    });
    if (!res.ok) throw new Error(`Failed to update case labels (${res.status})`);
    return await res.json();
  },

  async getEvaluators(projectId?: string): Promise<EvaluatorRecord[]> {
    const qs = projectId ? `?project_id=${projectId}` : "";
    const res = await fetch(`${API_BASE_URL}/evaluators${qs}`, { headers: authHeaders() });
    if (!res.ok) throw new Error(`Failed to fetch evaluators (${res.status})`);
    const data = await res.json();
    return data.evaluators || [];
  },

  async getReport(runId: string): Promise<{ summary: Record<string, unknown>; report_markdown: string; report_csv?: string } | null> {
    const res = await fetch(`${API_BASE_URL}/reports/${runId}`, { headers: authHeaders() });
    if (res.status === 404) return null;
    if (!res.ok) throw new Error(`Failed to fetch report (${res.status})`);
    return await res.json();
  },

  async downloadReport(
    runId: string,
    format: "json" | "csv"
  ): Promise<{ content: string; filename: string; mimeType: string }> {
    const qs = format === "csv" ? "?format=csv" : "";
    const res = await fetch(`${API_BASE_URL}/reports/${runId}${qs}`, { headers: authHeaders() });
    if (!res.ok) {
      throw new Error(`Failed to download ${format.toUpperCase()} report (${res.status})`);
    }
    if (format === "csv") {
      return {
        content: await res.text(),
        filename: `report_${runId}.csv`,
        mimeType: "text/csv;charset=utf-8",
      };
    }
    const data = await res.json();
    return {
      content: JSON.stringify(data, null, 2),
      filename: `report_${runId}.json`,
      mimeType: "application/json;charset=utf-8",
    };
  },
};
