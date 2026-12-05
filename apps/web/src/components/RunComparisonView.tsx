"use client";

import React, { useEffect, useState } from "react";
import { GitCompare, ArrowRight, AlertTriangle, CheckCircle2 } from "lucide-react";
import { ComparisonResponse, EvaluationRunRecord, api } from "@/lib/api";

interface RunComparisonViewProps {
  runs: EvaluationRunRecord[];
}

export const RunComparisonView: React.FC<RunComparisonViewProps> = ({ runs }) => {
  const completedRuns = runs.filter((r) => r.status === "COMPLETED");
  const [baselineRunId, setBaselineRunId] = useState<string>("");
  const [candidateRunId, setCandidateRunId] = useState<string>("");
  const [comparisonData, setComparisonData] = useState<ComparisonResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (completedRuns.length > 0 && !candidateRunId) {
      setCandidateRunId(completedRuns[0].id);
    }
    if (completedRuns.length > 1 && !baselineRunId) {
      setBaselineRunId(completedRuns[1].id);
    } else if (completedRuns.length === 1 && !baselineRunId) {
      setBaselineRunId(completedRuns[0].id);
    }
  }, [completedRuns, baselineRunId, candidateRunId]);

  useEffect(() => {
    if (!baselineRunId || !candidateRunId) {
      setComparisonData(null);
      return;
    }
    setLoading(true);
    setError(null);
    api
      .compareRuns(baselineRunId, candidateRunId)
      .then((res) => setComparisonData(res))
      .catch((err) => setError(err instanceof Error ? err.message : "Comparison failed"))
      .finally(() => setLoading(false));
  }, [baselineRunId, candidateRunId]);

  if (completedRuns.length === 0) {
    return (
      <div className="p-12 rounded-2xl glass-panel text-center text-xs text-slate-400">
        No completed evaluation runs available to compare yet.
      </div>
    );
  }

  const baselineRun = completedRuns.find((r) => r.id === baselineRunId);
  const candidateRun = completedRuns.find((r) => r.id === candidateRunId);
  const baseScore = baselineRun?.overall_score ?? null;
  const candScore = candidateRun?.overall_score ?? null;
  const scoreDelta =
    comparisonData?.comparison?.mean_delta ??
    (baseScore !== null && candScore !== null ? candScore - baseScore : null);

  return (
    <div className="space-y-6">
      <div className="p-6 rounded-2xl glass-panel flex flex-col md:flex-row items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-indigo-500/10 text-indigo-400">
            <GitCompare className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-white tracking-tight">
              Evaluation Run Comparison &amp; Evidence Diff
            </h2>
            <p className="text-xs text-slate-400">
              Statistical comparison and per-case structured evidence from live evaluation results
            </p>
          </div>
        </div>

        <div className="flex items-center gap-3 text-xs">
          <div className="flex items-center gap-2">
            <span className="text-slate-400 font-semibold">Baseline:</span>
            <select
              value={baselineRunId}
              onChange={(e) => setBaselineRunId(e.target.value)}
              className="bg-slate-900 border border-slate-700 text-slate-200 px-3 py-1.5 rounded-lg font-mono text-xs"
            >
              {completedRuns.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} ({r.overall_score !== null && r.overall_score !== undefined ? `${(r.overall_score * 100).toFixed(1)}%` : "N/A"})
                </option>
              ))}
            </select>
          </div>

          <ArrowRight className="w-4 h-4 text-slate-500" />

          <div className="flex items-center gap-2">
            <span className="text-slate-400 font-semibold">Candidate:</span>
            <select
              value={candidateRunId}
              onChange={(e) => setCandidateRunId(e.target.value)}
              className="bg-slate-900 border border-slate-700 text-slate-200 px-3 py-1.5 rounded-lg font-mono text-xs"
            >
              {completedRuns.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} ({r.overall_score !== null && r.overall_score !== undefined ? `${(r.overall_score * 100).toFixed(1)}%` : "N/A"})
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="p-5 rounded-2xl glass-panel border-emerald-500/20">
          <div className="text-xs text-slate-400 font-semibold uppercase">Baseline Score</div>
          <div className="text-3xl font-extrabold text-emerald-400 mt-2">
            {baseScore !== null ? `${(baseScore * 100).toFixed(1)}%` : "—"}
          </div>
          <div className="text-[11px] text-slate-400 mt-1">{baselineRun?.name || "—"}</div>
        </div>

        <div className="p-5 rounded-2xl glass-panel border-indigo-500/20">
          <div className="text-xs text-slate-400 font-semibold uppercase">Candidate Score</div>
          <div className="text-3xl font-extrabold text-indigo-300 mt-2">
            {candScore !== null ? `${(candScore * 100).toFixed(1)}%` : "—"}
          </div>
          <div className="text-[11px] text-slate-400 mt-1">{candidateRun?.name || "—"}</div>
        </div>

        <div className="p-5 rounded-2xl glass-panel border-rose-500/20">
          <div className="text-xs text-slate-400 font-semibold uppercase">Mean Delta</div>
          <div className={`text-3xl font-extrabold mt-2 ${scoreDelta !== null && scoreDelta < 0 ? "text-rose-400" : "text-emerald-400"}`}>
            {scoreDelta !== null ? (scoreDelta > 0 ? `+${scoreDelta.toFixed(3)}` : scoreDelta.toFixed(3)) : "—"}
          </div>
          <div className="text-[11px] text-slate-400 mt-1">
            {comparisonData?.comparison.is_statistically_significant
              ? `Significant (p=${comparisonData.comparison.p_value?.toFixed(4) ?? "bootstrap"})`
              : "No statistically significant shift"}
          </div>
        </div>

        <div className="p-5 rounded-2xl glass-panel">
          <div className="text-xs text-slate-400 font-semibold uppercase">Effect Size (Cohen&apos;s d)</div>
          <div className="text-3xl font-extrabold text-white mt-2">
            {comparisonData?.comparison.effect_size !== null && comparisonData?.comparison.effect_size !== undefined
              ? comparisonData.comparison.effect_size.toFixed(3)
              : "—"}
          </div>
          <div className="text-[11px] text-slate-400 mt-1">
            Pass rate delta: {comparisonData ? `${(comparisonData.comparison.pass_rate_delta * 100).toFixed(1)}%` : "—"}
          </div>
        </div>
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
          {error}
        </div>
      )}

      <div className="rounded-2xl glass-panel p-6">
        <h3 className="text-sm font-bold text-white mb-4">
          Per-Case Results &amp; Structured Evidence {loading ? "(Loading...)" : ""}
        </h3>

        <div className="space-y-3">
          {(comparisonData?.case_diffs || []).map((diff) => (
            <div key={diff.case_key} className="p-4 rounded-xl bg-slate-900/60 border border-slate-800 space-y-2">
              <div className="flex items-center justify-between text-xs">
                <div className="flex items-center gap-2">
                  {diff.evidence.length > 0 ? (
                    <AlertTriangle className="w-4 h-4 text-rose-400" />
                  ) : (
                    <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                  )}
                  <span className="font-mono font-bold text-white">{diff.case_key}</span>
                </div>
                <div className="flex items-center gap-4 font-mono">
                  <span className="text-slate-400">
                    Base: {diff.baseline_score !== null ? diff.baseline_score.toFixed(3) : "SKIP"}
                  </span>
                  <span className="text-slate-200">
                    Cand: {diff.candidate_score !== null ? diff.candidate_score.toFixed(3) : "SKIP"}
                  </span>
                  <span className={diff.score_delta !== null && diff.score_delta < 0 ? "text-rose-400 font-bold" : "text-emerald-400"}>
                    {diff.score_delta !== null ? (diff.score_delta > 0 ? `+${diff.score_delta.toFixed(3)}` : diff.score_delta.toFixed(3)) : "—"}
                  </span>
                </div>
              </div>

              {diff.evidence.length > 0 && (
                <div className="pl-6 space-y-1">
                  {diff.evidence.map((ev, idx) => (
                    <div key={idx} className="text-[11px] font-mono text-rose-300 bg-rose-950/30 border border-rose-500/20 rounded px-2.5 py-1.5">
                      [{ev.evidence_type}] {ev.message}
                    </div>
                  ))}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
};
