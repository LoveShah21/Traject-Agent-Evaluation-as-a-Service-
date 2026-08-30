"use client";

import React, { useState } from "react";
import {
  GitCompare,
  CheckCircle2,
  AlertTriangle,
  ArrowRight,
  ShieldAlert,
  Wrench,
  Cpu,
} from "lucide-react";
import { EvaluationRunRecord } from "@/lib/api";

interface RunComparisonViewProps {
  runs: EvaluationRunRecord[];
}

export const RunComparisonView: React.FC<RunComparisonViewProps> = ({ runs }) => {
  const [baselineRunId, setBaselineRunId] = useState<string>(
    runs.length > 1 ? runs[1].id : runs[0]?.id || "run-1"
  );
  const [candidateRunId, setCandidateRunId] = useState<string>(
    runs[0]?.id || "run-2"
  );

  const baselineRun = runs.find((r) => r.id === baselineRunId) || runs[1] || runs[0];
  const candidateRun = runs.find((r) => r.id === candidateRunId) || runs[0];

  const baseScore = baselineRun?.overall_score ?? 0.98;
  const candScore = candidateRun?.overall_score ?? 0.72;
  const scoreDelta = (candScore - baseScore).toFixed(3);

  return (
    <div className="space-y-6">
      {/* Comparison Selectors & Header */}
      <div className="p-6 rounded-2xl glass-panel flex flex-col md:flex-row items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-indigo-500/10 text-indigo-400">
            <GitCompare className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-white tracking-tight">
              Evaluation Run Trajectory Diff
            </h2>
            <p className="text-xs text-slate-400">
              Side-by-side trajectory alignment & structured mismatch operation breakdown
            </p>
          </div>
        </div>

        {/* Run Selector Dropdowns */}
        <div className="flex items-center gap-3 text-xs">
          <div className="flex items-center gap-2">
            <span className="text-slate-400 font-semibold">Baseline:</span>
            <select
              value={baselineRunId}
              onChange={(e) => setBaselineRunId(e.target.value)}
              className="bg-slate-900 border border-slate-700 text-slate-200 px-3 py-1.5 rounded-lg font-mono text-xs focus:ring-1 focus:ring-indigo-500"
            >
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} ({(Number(r.overall_score || 0) * 100).toFixed(0)}%)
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
              className="bg-slate-900 border border-slate-700 text-slate-200 px-3 py-1.5 rounded-lg font-mono text-xs focus:ring-1 focus:ring-indigo-500"
            >
              {runs.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.name} ({(Number(r.overall_score || 0) * 100).toFixed(0)}%)
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* Score Comparison Summary Cards */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <div className="p-5 rounded-2xl glass-panel border-emerald-500/20">
          <div className="text-xs text-slate-400 font-semibold uppercase">Baseline Score</div>
          <div className="text-3xl font-extrabold text-emerald-400 mt-2">
            {(baseScore * 100).toFixed(1)}%
          </div>
          <div className="text-[11px] text-slate-400 mt-1">{baselineRun?.name || "Baseline v1.0.0"}</div>
        </div>

        <div className="p-5 rounded-2xl glass-panel border-indigo-500/20">
          <div className="text-xs text-slate-400 font-semibold uppercase">Candidate Score</div>
          <div className="text-3xl font-extrabold text-indigo-300 mt-2">
            {(candScore * 100).toFixed(1)}%
          </div>
          <div className="text-[11px] text-slate-400 mt-1">{candidateRun?.name || "Candidate v1.1.0"}</div>
        </div>

        <div className="p-5 rounded-2xl glass-panel border-rose-500/20">
          <div className="text-xs text-slate-400 font-semibold uppercase">Score Delta</div>
          <div className={`text-3xl font-extrabold mt-2 ${Number(scoreDelta) < 0 ? "text-rose-400" : "text-emerald-400"}`}>
            {Number(scoreDelta) > 0 ? `+${scoreDelta}` : scoreDelta}
          </div>
          <div className="text-[11px] text-rose-400 mt-1">
            {Number(scoreDelta) <= -0.05 ? "🚨 Regression Threshold Breached" : "Within Normal Variance"}
          </div>
        </div>
      </div>

      {/* Trajectory Step-by-Step Diff Comparison Grid */}
      <div className="rounded-2xl glass-panel p-6">
        <h3 className="text-sm font-bold text-white mb-4">Trajectory Step-by-Step Alignment</h3>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
          {/* Baseline Trajectory (Left) */}
          <div className="space-y-3">
            <div className="text-xs font-bold uppercase tracking-wider text-emerald-400 flex items-center gap-1.5 pb-2 border-b border-slate-800">
              <CheckCircle2 className="w-3.5 h-3.5" />
              <span>Baseline Trajectory (Golden Execution)</span>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-1">
              <div className="text-xs font-semibold text-slate-200 flex items-center gap-2">
                <Wrench className="w-3.5 h-3.5 text-amber-400" />
                <span>Step 1: web_search</span>
              </div>
              <div className="text-[11px] font-mono text-slate-400">query: &quot;Paris flights&quot;</div>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-1">
              <div className="text-xs font-semibold text-slate-200 flex items-center gap-2">
                <Cpu className="w-3.5 h-3.5 text-blue-400" />
                <span>Step 2: retrieval</span>
              </div>
              <div className="text-[11px] font-mono text-slate-400">collection: &quot;flight_policies&quot;</div>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-1">
              <div className="text-xs font-semibold text-slate-200 flex items-center gap-2">
                <Wrench className="w-3.5 h-3.5 text-amber-400" />
                <span>Step 3: calculator</span>
              </div>
              <div className="text-[11px] font-mono text-slate-400">expression: &quot;800 + (2 * 75)&quot;</div>
            </div>
          </div>

          {/* Candidate Trajectory with Diff Highlights (Right) */}
          <div className="space-y-3">
            <div className="text-xs font-bold uppercase tracking-wider text-indigo-400 flex items-center gap-1.5 pb-2 border-b border-slate-800">
              <GitCompare className="w-3.5 h-3.5" />
              <span>Candidate Trajectory (Observed Diff)</span>
            </div>

            <div className="p-3.5 rounded-xl bg-slate-900/60 border border-slate-800 space-y-1">
              <div className="text-xs font-semibold text-slate-200 flex items-center gap-2">
                <Wrench className="w-3.5 h-3.5 text-amber-400" />
                <span>Step 1: web_search</span>
              </div>
              <div className="text-[11px] font-mono text-slate-400">query: &quot;Paris flights&quot;</div>
            </div>

            {/* Mismatch: Missing retrieval event */}
            <div className="p-3.5 rounded-xl bg-rose-950/20 border border-rose-800/40 space-y-1.5">
              <div className="flex items-center justify-between">
                <div className="text-xs font-semibold text-rose-300 flex items-center gap-2">
                  <ShieldAlert className="w-3.5 h-3.5 text-rose-400" />
                  <span>Step 2: MISSING_EVENT</span>
                </div>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-rose-500/20 text-rose-300 border border-rose-500/30">
                  missing_event: retrieval
                </span>
              </div>
              <div className="text-[11px] text-rose-300/80">
                Agent skipped mandatory policy retrieval step before computation.
              </div>
            </div>

            <div className="p-3.5 rounded-xl bg-amber-950/20 border border-amber-800/40 space-y-1.5">
              <div className="flex items-center justify-between">
                <div className="text-xs font-semibold text-amber-300 flex items-center gap-2">
                  <Wrench className="w-3.5 h-3.5 text-amber-400" />
                  <span>Step 3: calculator</span>
                </div>
                <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/30">
                  invalid_arguments
                </span>
              </div>
              <div className="text-[11px] font-mono text-amber-200">
                expression: &quot;800 + 50&quot; (Baggage fee policy not factored)
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
