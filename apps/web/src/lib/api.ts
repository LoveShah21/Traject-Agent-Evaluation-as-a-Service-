const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000/api/v1";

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

export interface SessionRecord {
  id: string;
  project_id: string;
  trace_id: string;
  agent_version_id: string;
  trajectory_hash: string;
  status: string;
  started_at: string;
  ended_at: string;
  trajectory?: {
    trace_id: string;
    is_complete: boolean;
    events: Array<{
      event_id: string;
      span_id: string;
      parent_span_id?: string;
      event_type: string;
      name: string;
      tool_name?: string;
      arguments?: any;
      result?: any;
      error?: string;
      timestamp: string;
      metadata: Record<string, any>;
    }>;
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
  status: string;
  overall_score?: number;
  is_regression: boolean;
  started_at?: string;
  completed_at?: string;
}

export interface RegressionEventRecord {
  id: string;
  project_id: string;
  evaluation_run_id: string;
  baseline_run_id?: string;
  regression_type: string;
  severity: "CRITICAL" | "WARNING" | "INFO";
  baseline_score?: number;
  current_score: number;
  score_delta: number;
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

export interface DatasetCaseRecord {
  id: string;
  case_key: string;
  input: string;
  expected_output?: string;
  expected_trajectory?: Array<{ tool: string; args?: any }>;
  constraints: Record<string, any>;
}

export const api = {
  async getTraces(): Promise<TraceRecord[]> {
    try {
      const res = await fetch(`${API_BASE_URL}/traces`);
      if (!res.ok) throw new Error("Failed to fetch traces");
      const data = await res.json();
      return data.traces || [];
    } catch {
      return [];
    }
  },

  async getSessions(): Promise<SessionRecord[]> {
    try {
      const res = await fetch(`${API_BASE_URL}/sessions`);
      if (!res.ok) throw new Error("Failed to fetch sessions");
      const data = await res.json();
      return data.sessions || [];
    } catch {
      return [];
    }
  },

  async getSession(id: string): Promise<SessionRecord | null> {
    try {
      const res = await fetch(`${API_BASE_URL}/sessions/${id}`);
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  },

  async getEvaluationRuns(): Promise<EvaluationRunRecord[]> {
    try {
      const res = await fetch(`${API_BASE_URL}/evaluation-runs`);
      if (!res.ok) throw new Error("Failed to fetch runs");
      const data = await res.json();
      return data.runs || [];
    } catch {
      return [];
    }
  },

  async getRegressions(): Promise<RegressionEventRecord[]> {
    try {
      const res = await fetch(`${API_BASE_URL}/regressions`);
      if (!res.ok) throw new Error("Failed to fetch regressions");
      const data = await res.json();
      return data.regressions || [];
    } catch {
      return [];
    }
  },

  async acknowledgeRegression(id: string): Promise<boolean> {
    try {
      const res = await fetch(`${API_BASE_URL}/regressions/${id}/acknowledge`, {
        method: "POST",
      });
      return res.ok;
    } catch {
      return false;
    }
  },

  async getDatasets(): Promise<DatasetRecord[]> {
    try {
      const res = await fetch(`${API_BASE_URL}/datasets`);
      if (!res.ok) throw new Error("Failed to fetch datasets");
      const data = await res.json();
      return data.datasets || [];
    } catch {
      return [];
    }
  },

  async getReport(runId: string): Promise<{ summary: any; report_markdown: string } | null> {
    try {
      const res = await fetch(`${API_BASE_URL}/reports/${runId}`);
      if (!res.ok) return null;
      return await res.json();
    } catch {
      return null;
    }
  }
};
