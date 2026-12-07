"use client";

import React from "react";
import {
  Activity,
  CheckCircle2,
  AlertTriangle,
  Clock,
  ArrowUpRight,
  TrendingUp,
  Server,
  Zap,
} from "lucide-react";
import {
  EvaluationRunRecord,
  RegressionEventRecord,
  ScoreHistoryResponse,
  SessionRecord,
  TraceRecord,
} from "@/lib/api";
import { SpcTrendChart } from "@/components/SpcTrendChart";
import { NavTab } from "@/components/Sidebar";

interface OverviewViewProps {
  traces: TraceRecord[];
  sessions: SessionRecord[];
  runs: EvaluationRunRecord[];
  regressions: RegressionEventRecord[];
  scoreHistory: ScoreHistoryResponse | null;
  onNavigateTab: (tab: NavTab) => void;
}

export const OverviewView: React.FC<OverviewViewProps> = ({
  traces,
  sessions,
  runs,
  regressions,
  scoreHistory,
  onNavigateTab,
}) => {
  const activeAlerts = regressions.filter((r) => !r.acknowledged);
  const completedRuns = runs.filter(
    (r) => r.status === "COMPLETED" && r.overall_score !== null && r.overall_score !== undefined
  );
  const avgScore =
    completedRuns.length > 0
      ? completedRuns.reduce((acc, r) => acc + Number(r.overall_score || 0), 0) /
      completedRuns.length
      : null;

  const sessionDurationsMs = sessions
    .map((s) => {
      if (!s.started_at || !s.ended_at) return null;
      const diff = new Date(s.ended_at).getTime() - new Date(s.started_at).getTime();
      return Number.isFinite(diff) && diff >= 0 ? diff : null;
    })
    .filter((d): d is number => d !== null);

  const avgLatencyMs =
    sessionDurationsMs.length > 0
      ? Math.round(sessionDurationsMs.reduce((a, b) => a + b, 0) / sessionDurationsMs.length)
      : null;

  return (
    <div className="space-y-6">
      {/* KPI Cards Row */}
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <div className="p-5 rounded-2xl glass-panel glass-panel-hover flex flex-col justify-between">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-semibold uppercase tracking-wider">Traces Ingested</span>
            <div className="p-2 rounded-xl bg-indigo-500/10 text-indigo-400">
              <Activity className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-4">
            <div className="text-3xl font-extrabold text-white tracking-tight">
              {traces.length}
            </div>
            <div className="text-[11px] text-emerald-400 font-medium flex items-center gap-1 mt-1">
              <TrendingUp className="w-3 h-3" />
              <span>OTel OTLP Ingestion Active</span>
            </div>
          </div>
        </div>

        <div className="p-5 rounded-2xl glass-panel glass-panel-hover flex flex-col justify-between">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-semibold uppercase tracking-wider">Composite Score</span>
            <div className="p-2 rounded-xl bg-emerald-500/10 text-emerald-400">
              <CheckCircle2 className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-4">
            <div className="text-3xl font-extrabold text-white tracking-tight">
              {avgScore !== null ? `${(avgScore * 100).toFixed(1)}%` : "—"}
            </div>
            <div className="text-[11px] text-slate-400 font-medium mt-1">
              Avg across {completedRuns.length} completed runs
            </div>
          </div>
        </div>

        <div className="p-5 rounded-2xl glass-panel glass-panel-hover flex flex-col justify-between">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-semibold uppercase tracking-wider">Active Regressions</span>
            <div className={`p-2 rounded-xl ${activeAlerts.length > 0 ? "bg-rose-500/10 text-rose-400" : "bg-slate-800 text-slate-400"}`}>
              <AlertTriangle className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-4">
            <div className="text-3xl font-extrabold text-white tracking-tight">
              {activeAlerts.length}
            </div>
            <div className={`text-[11px] font-medium mt-1 ${activeAlerts.length > 0 ? "text-rose-400" : "text-emerald-400"}`}>
              {activeAlerts.length > 0 ? "Requires review / RCA" : "All baselines within SPC limits"}
            </div>
          </div>
        </div>

        <div className="p-5 rounded-2xl glass-panel glass-panel-hover flex flex-col justify-between">
          <div className="flex items-center justify-between text-slate-400">
            <span className="text-xs font-semibold uppercase tracking-wider">Avg Session Latency</span>
            <div className="p-2 rounded-xl bg-amber-500/10 text-amber-400">
              <Clock className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-4">
            <div className="text-3xl font-extrabold text-white tracking-tight">
              {avgLatencyMs !== null ? `${avgLatencyMs}ms` : "—"}
            </div>
            <div className="text-[11px] text-slate-400 font-medium mt-1">
              Across {sessions.length} normalized sessions
            </div>
          </div>
        </div>
      </div>

      {/* Score Trend & SPC Control Chart */}
      <div className="p-6 rounded-2xl glass-panel space-y-3">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-sm font-bold text-white tracking-tight">
              Quality Score Trend &amp; SPC Control Limits
            </h2>
            <p className="text-xs text-slate-400">
              Chronological composite score with Shewhart 3-sigma control limits and regression markers
            </p>
          </div>
          {scoreHistory && scoreHistory.points.length > 0 && (
            <div className="flex items-center gap-4 text-xs font-mono">
              <span className="text-slate-400">UCL: <b className="text-emerald-400">{scoreHistory.spc.ucl.toFixed(3)}</b></span>
              <span className="text-slate-400">Mean: <b className="text-indigo-400">{scoreHistory.spc.mean.toFixed(3)}</b></span>
              <span className="text-slate-400">LCL: <b className="text-rose-400">{scoreHistory.spc.lcl.toFixed(3)}</b></span>
            </div>
          )}
        </div>
        <SpcTrendChart history={scoreHistory} />
      </div>

      {/* Main Grid: Recent Evaluation Runs & Active Alerts */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 p-6 rounded-2xl glass-panel">
          <div className="flex items-center justify-between mb-4">
            <div>
              <h2 className="text-sm font-bold text-white tracking-tight">Recent Evaluation Runs</h2>
              <p className="text-xs text-slate-400">Immutable benchmark runs with composite scoring</p>
            </div>
            <button
              onClick={() => onNavigateTab("comparison")}
              className="text-xs text-indigo-400 hover:text-indigo-300 font-semibold flex items-center gap-1 transition-colors"
            >
              <span>Compare Runs</span>
              <ArrowUpRight className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-slate-400">
                  <th className="pb-3 font-semibold">Run Name</th>
                  <th className="pb-3 font-semibold">Trigger</th>
                  <th className="pb-3 font-semibold">Composite Score</th>
                  <th className="pb-3 font-semibold">Status</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60">
                {runs.length > 0 ? (
                  runs.slice(0, 5).map((run) => (
                    <tr key={run.id} className="hover:bg-slate-800/20 transition-colors">
                      <td className="py-3 font-medium text-slate-200">{run.name}</td>
                      <td className="py-3 font-mono text-[11px] text-slate-400">{run.trigger}</td>
                      <td className="py-3">
                        <span className="font-mono font-bold text-indigo-300">
                          {run.overall_score !== undefined && run.overall_score !== null
                            ? `${(run.overall_score * 100).toFixed(1)}%`
                            : run.status === "COMPLETED"
                              ? "No score (skipped)"
                              : run.status === "FAILED"
                                ? "N/A"
                                : "Evaluating..."}
                        </span>
                      </td>
                      <td className="py-3">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${run.is_regression
                              ? "bg-rose-500/20 text-rose-300 border border-rose-500/30"
                              : run.status === "FAILED"
                                ? "bg-rose-500/20 text-rose-300 border border-rose-500/30"
                                : "bg-emerald-500/20 text-emerald-300 border border-emerald-500/30"
                            }`}
                        >
                          {run.is_regression ? "REGRESSED" : run.status}
                        </span>
                      </td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan={4} className="py-6 text-center text-slate-500">
                      No evaluation runs recorded yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>

        <div className="p-6 rounded-2xl glass-panel space-y-4">
          <div className="flex items-center gap-2 text-sm font-bold text-white">
            <Server className="w-4 h-4 text-indigo-400" />
            <span>Telemetry Pipeline</span>
          </div>

          <div className="space-y-3 text-xs">
            <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-emerald-400" />
                <span className="text-slate-300 font-medium">Ingested Traces</span>
              </div>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                {traces.length}
              </span>
            </div>

            <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-emerald-400" />
                <span className="text-slate-300 font-medium">Normalized Sessions</span>
              </div>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-emerald-500/10 text-emerald-400 border border-emerald-500/20">
                {sessions.length}
              </span>
            </div>

            <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Zap className="w-4 h-4 text-indigo-400" />
                <span className="text-slate-300 font-medium">Evaluation Runs</span>
              </div>
              <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                {runs.length}
              </span>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
