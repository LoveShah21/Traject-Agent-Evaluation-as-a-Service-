"use client";

import React, { useState } from "react";
import {
  AlertTriangle,
  Activity,
  Download,
  ShieldAlert,
} from "lucide-react";
import { RegressionEventRecord, ScoreHistoryResponse, api } from "@/lib/api";
import { SpcTrendChart } from "@/components/SpcTrendChart";

interface RegressionAlertsViewProps {
  regressions: RegressionEventRecord[];
  scoreHistory: ScoreHistoryResponse | null;
  onRefresh: () => void;
}

export const RegressionAlertsView: React.FC<RegressionAlertsViewProps> = ({
  regressions,
  scoreHistory,
  onRefresh,
}) => {
  const [selectedEventId, setSelectedEventId] = useState<string | null>(
    regressions.length > 0 ? regressions[0].id : null
  );
  const [acknowledging, setAcknowledging] = useState<string | null>(null);
  const [downloading, setDownloading] = useState<"json" | "csv" | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  const selectedEvent =
    regressions.find((r) => r.id === selectedEventId) || regressions[0];

  const handleAcknowledge = async (id: string) => {
    setAcknowledging(id);
    await api.acknowledgeRegression(id);
    setAcknowledging(null);
    onRefresh();
  };

  const handleDownload = async (format: "json" | "csv") => {
    if (!selectedEvent) return;
    setDownloading(format);
    setDownloadError(null);
    try {
      const { content, filename, mimeType } = await api.downloadReport(
        selectedEvent.evaluation_run_id,
        format
      );
      const blob = new Blob([content], { type: mimeType });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch (err) {
      setDownloadError(err instanceof Error ? err.message : "Download failed");
    } finally {
      setDownloading(null);
    }
  };

  return (
    <div className="space-y-6">
      {/* Header & SPC Control Chart */}
      <div className="p-6 rounded-2xl glass-panel space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="p-2.5 rounded-xl bg-rose-500/10 text-rose-400">
              <Activity className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-sm font-bold text-white tracking-tight">
                Statistical Process Control (SPC) Chart
              </h2>
              <p className="text-xs text-slate-400">
                Shewhart 3-sigma control limits and Western Electric anomaly detection
              </p>
            </div>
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

      {/* Regression Alerts & Root Cause Breakdown */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-5 rounded-2xl glass-panel p-4 flex flex-col space-y-3">
          <div className="flex items-center gap-2 text-xs font-bold text-white uppercase tracking-wider px-2">
            <AlertTriangle className="w-4 h-4 text-rose-400" />
            <span>Active Regression Incidents ({regressions.length})</span>
          </div>

          <div className="space-y-2 overflow-y-auto">
            {regressions.length > 0 ? (
              regressions.map((r) => {
                const isSelected = r.id === selectedEvent?.id;
                return (
                  <button
                    key={r.id}
                    onClick={() => setSelectedEventId(r.id)}
                    className={`w-full text-left p-3.5 rounded-xl border transition-all ${isSelected
                      ? "bg-rose-950/20 border-rose-500/50 text-white shadow-sm"
                      : "bg-slate-900/40 border-slate-800/80 hover:bg-slate-800/40 text-slate-300"
                      }`}
                  >
                    <div className="flex items-center justify-between">
                      <span
                        className={`px-2 py-0.5 rounded text-[10px] font-bold ${r.severity === "CRITICAL"
                          ? "bg-rose-500/20 text-rose-300 border border-rose-500/30"
                          : "bg-amber-500/20 text-amber-300 border border-amber-500/30"
                          }`}
                      >
                        {r.severity}
                      </span>
                      <span className="text-xs font-mono font-bold text-rose-400">
                        {r.score_delta > 0 ? `+${r.score_delta.toFixed(3)}` : r.score_delta.toFixed(3)}
                      </span>
                    </div>

                    <div className="text-xs font-semibold text-slate-200 mt-2">
                      Primary Cause: {r.root_cause_analysis?.primary_cause || "UNKNOWN"}
                    </div>

                    <div className="text-[10px] text-slate-400 mt-1 flex items-center justify-between">
                      <span>Score: {r.current_score.toFixed(3)}</span>
                      <span className={r.acknowledged ? "text-emerald-400" : "text-amber-400 font-semibold"}>
                        {r.acknowledged ? "Acknowledged" : "Needs Action"}
                      </span>
                    </div>
                  </button>
                );
              })
            ) : (
              <div className="p-8 text-center text-xs text-slate-500">
                No regression incidents detected. All agent trajectories operating within 3-sigma limits.
              </div>
            )}
          </div>
        </div>

        <div className="lg:col-span-7 rounded-2xl glass-panel p-6">
          {selectedEvent ? (
            <div className="space-y-5">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div>
                  <h3 className="text-sm font-bold text-white flex items-center gap-2">
                    <ShieldAlert className="w-4 h-4 text-rose-400" />
                    <span>Root Cause Diagnostic</span>
                  </h3>
                  <span className="text-xs text-slate-400">Incident ID: {selectedEvent.id.slice(0, 13)}...</span>
                </div>

                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => handleDownload("json")}
                    disabled={downloading !== null}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition-all disabled:opacity-50"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>{downloading === "json" ? "Exporting..." : "JSON"}</span>
                  </button>
                  <button
                    type="button"
                    onClick={() => handleDownload("csv")}
                    disabled={downloading !== null}
                    className="inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-slate-200 text-xs font-semibold transition-all disabled:opacity-50"
                  >
                    <Download className="w-3.5 h-3.5" />
                    <span>{downloading === "csv" ? "Exporting..." : "CSV"}</span>
                  </button>
                  {!selectedEvent.acknowledged && (
                    <button
                      onClick={() => handleAcknowledge(selectedEvent.id)}
                      disabled={acknowledging === selectedEvent.id}
                      className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold shadow transition-all"
                    >
                      {acknowledging === selectedEvent.id ? "Acknowledging..." : "Acknowledge Alert"}
                    </button>
                  )}
                </div>
              </div>

              {downloadError && (
                <div className="rounded-lg bg-rose-950/40 border border-rose-500/40 px-3 py-2 text-xs text-rose-300">
                  {downloadError}
                </div>
              )}

              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                  Drift Attribution Analysis
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                  <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800">
                    <div className="text-[10px] text-slate-400 font-semibold">Prompt Drift</div>
                    <div className="text-base font-extrabold text-white mt-1">
                      {((selectedEvent.root_cause_analysis?.attribution?.prompt_drift ?? 0) * 100).toFixed(0)}%
                    </div>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800">
                    <div className="text-[10px] text-slate-400 font-semibold">Model Drift</div>
                    <div className="text-base font-extrabold text-white mt-1">
                      {((selectedEvent.root_cause_analysis?.attribution?.model_drift ?? 0) * 100).toFixed(0)}%
                    </div>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800">
                    <div className="text-[10px] text-slate-400 font-semibold">Tool Shift</div>
                    <div className="text-base font-extrabold text-indigo-400 mt-1">
                      {((selectedEvent.root_cause_analysis?.attribution?.tool_shift ?? 0) * 100).toFixed(0)}%
                    </div>
                  </div>
                  <div className="p-3 rounded-xl bg-slate-900/60 border border-slate-800">
                    <div className="text-[10px] text-slate-400 font-semibold">Retrieval Drift</div>
                    <div className="text-base font-extrabold text-white mt-1">
                      {((selectedEvent.root_cause_analysis?.attribution?.retrieval_drift ?? 0) * 100).toFixed(0)}%
                    </div>
                  </div>
                </div>
              </div>

              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                  Diagnostic Findings
                </div>
                <ul className="space-y-1 text-xs text-slate-300">
                  {(selectedEvent.root_cause_analysis?.findings || []).map((f, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <span className="text-rose-400">*</span>
                      <span>{f}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <div>
                <div className="text-xs font-bold uppercase tracking-wider text-slate-400 mb-2">
                  Recommended Actions
                </div>
                <ul className="space-y-1 text-xs text-slate-300">
                  {(selectedEvent.root_cause_analysis?.suggested_actions || []).map((a, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <span className="text-emerald-400">+</span>
                      <span>{a}</span>
                    </li>
                  ))}
                </ul>
              </div>
            </div>
          ) : (
            <div className="p-12 text-center text-slate-500 text-xs">
              Select a regression alert to view RCA diagnostic details.
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
