"use client";

import React, { useEffect, useState } from "react";
import { X, Play, Loader2, CheckCircle2, AlertCircle } from "lucide-react";
import {
  api,
  AgentVersionRecord,
  DatasetRecord,
  DatasetVersionRecord,
  EvaluationRunRecord,
  EvaluatorRecord,
} from "@/lib/api";

interface TriggerRunModalProps {
  isOpen: boolean;
  onClose: () => void;
  projectId: string;
  agentVersions: AgentVersionRecord[];
  selectedAgentVersionId: string;
  datasets: DatasetRecord[];
  runs: EvaluationRunRecord[];
  onCompleted: () => void;
}

export const TriggerRunModal: React.FC<TriggerRunModalProps> = ({
  isOpen,
  onClose,
  projectId,
  agentVersions,
  selectedAgentVersionId,
  datasets,
  runs,
  onCompleted,
}) => {
  const [name, setName] = useState("");
  const [agentVersionId, setAgentVersionId] = useState(selectedAgentVersionId);
  const [datasetId, setDatasetId] = useState(datasets[0]?.id || "");
  const [versions, setVersions] = useState<DatasetVersionRecord[]>([]);
  const [datasetVersionId, setDatasetVersionId] = useState("");
  const [evaluators, setEvaluators] = useState<EvaluatorRecord[]>([]);
  const [selectedEvalVerIds, setSelectedEvalVerIds] = useState<string[]>([]);
  const [runType, setRunType] = useState("CANDIDATE");
  const [baselineRunId, setBaselineRunId] = useState("");
  const [activeRun, setActiveRun] = useState<EvaluationRunRecord | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    setAgentVersionId(selectedAgentVersionId || agentVersions[0]?.id || "");
  }, [selectedAgentVersionId, agentVersions]);

  useEffect(() => {
    if (!datasetId && datasets.length > 0) {
      setDatasetId(datasets[0].id);
    }
  }, [datasets, datasetId]);

  useEffect(() => {
    if (!isOpen || !projectId) return;
    api
      .getEvaluators(projectId)
      .then((evs) => {
        setEvaluators(evs);
        const firstVer = evs[0]?.versions?.[0]?.id;
        if (firstVer && selectedEvalVerIds.length === 0) {
          setSelectedEvalVerIds([firstVer]);
        }
      })
      .catch((err) => setError(err.message));
  }, [isOpen, projectId, selectedEvalVerIds.length]);

  useEffect(() => {
    if (!datasetId) {
      setVersions([]);
      setDatasetVersionId("");
      return;
    }
    api
      .getDatasetVersions(datasetId)
      .then((vers) => {
        setVersions(vers);
        setDatasetVersionId(vers[0]?.id || "");
      })
      .catch((err) => setError(err.message));
  }, [datasetId]);

  useEffect(() => {
    if (!activeRun || !["PENDING", "RUNNING"].includes(activeRun.status)) return;
    const timer = setInterval(async () => {
      try {
        const updated = await api.getEvaluationRun(activeRun.id);
        setActiveRun(updated);
        if (!["PENDING", "RUNNING"].includes(updated.status)) {
          clearInterval(timer);
          setSubmitting(false);
          onCompleted();
        }
      } catch (err) {
        clearInterval(timer);
        setSubmitting(false);
        setError(err instanceof Error ? err.message : "Polling failed");
      }
    }, 1000);
    return () => clearInterval(timer);
  }, [activeRun, onCompleted]);

  if (!isOpen) return null;

  const toggleEvaluator = (verId: string) => {
    setSelectedEvalVerIds((prev) =>
      prev.includes(verId) ? prev.filter((id) => id !== verId) : [...prev, verId]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    if (!datasetVersionId || !agentVersionId || selectedEvalVerIds.length === 0) {
      setError("Select an agent version, dataset version, and at least one evaluator.");
      return;
    }
    setSubmitting(true);
    try {
      const selectedConfigs = selectedEvalVerIds.map((verId) => {
        const ev = evaluators.find((eItem) => eItem.versions.some((v) => v.id === verId));
        const ver = ev?.versions.find((v) => v.id === verId);
        return {
          evaluator_version_id: verId,
          code_ref: ver?.code_ref || "trajectory_match",
          weight: 1.0,
        };
      });
      const run = await api.triggerEvaluationRun({
        project_id: projectId,
        dataset_version_id: datasetVersionId,
        agent_version_id: agentVersionId,
        name: name || undefined,
        run_type: runType,
        baseline_run_id: baselineRunId || undefined,
        evaluators: selectedConfigs,
      });
      setActiveRun(run);
      if (!["PENDING", "RUNNING"].includes(run.status)) {
        setSubmitting(false);
        onCompleted();
      }
    } catch (err) {
      setSubmitting(false);
      setError(err instanceof Error ? err.message : "Failed to trigger run");
    }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
      <div className="w-full max-w-lg rounded-2xl bg-[#0d1322] border border-slate-800 p-6 space-y-5 shadow-2xl">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-bold text-white">Trigger Evaluation Run</h3>
          <button onClick={onClose} className="text-slate-400 hover:text-white">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 text-xs">
          <div>
            <label className="block text-slate-400 mb-1">Run Name</label>
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g. Candidate v1.1.0 Eval"
              className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-slate-400 mb-1">Agent Version</label>
              <select
                value={agentVersionId}
                onChange={(e) => setAgentVersionId(e.target.value)}
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-white"
              >
                {agentVersions.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.version} ({v.model_name || "model"})
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Run Type</label>
              <select
                value={runType}
                onChange={(e) => setRunType(e.target.value)}
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-white"
              >
                <option value="CANDIDATE">CANDIDATE</option>
                <option value="BASELINE">BASELINE</option>
              </select>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-slate-400 mb-1">Dataset</label>
              <select
                value={datasetId}
                onChange={(e) => setDatasetId(e.target.value)}
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-white"
              >
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-slate-400 mb-1">Dataset Version</label>
              <select
                value={datasetVersionId}
                onChange={(e) => setDatasetVersionId(e.target.value)}
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-white"
              >
                {versions.map((v) => (
                  <option key={v.id} value={v.id}>
                    v{v.version} ({v.case_count ?? 0} cases)
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div>
            <label className="block text-slate-400 mb-1">Baseline Run (optional)</label>
            <select
              value={baselineRunId}
              onChange={(e) => setBaselineRunId(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-2 text-white"
            >
              <option value="">Auto (latest completed on dataset version)</option>
              {runs
                .filter((r) => r.status === "COMPLETED")
                .map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.name} ({r.overall_score !== null && r.overall_score !== undefined ? `${(r.overall_score * 100).toFixed(1)}%` : "N/A"})
                  </option>
                ))}
            </select>
          </div>

          <div>
            <label className="block text-slate-400 mb-1.5">Evaluators</label>
            <div className="space-y-1.5 max-h-32 overflow-y-auto bg-slate-900/60 border border-slate-800 rounded-lg p-2.5">
              {evaluators.map((ev) => {
                const verId = ev.versions[0]?.id;
                if (!verId) return null;
                return (
                  <label key={ev.id} className="flex items-center gap-2 text-slate-200 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={selectedEvalVerIds.includes(verId)}
                      onChange={() => toggleEvaluator(verId)}
                    />
                    <span>{ev.name}</span>
                    <span className="text-[10px] font-mono text-slate-500">({ev.evaluator_type})</span>
                  </label>
                );
              })}
            </div>
          </div>

          {error && (
            <div className="p-2.5 rounded-lg bg-rose-500/10 border border-rose-500/30 text-rose-300 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {activeRun && (
            <div className="p-3 rounded-lg bg-slate-900 border border-slate-700 flex items-center justify-between">
              <div className="flex items-center gap-2">
                {["PENDING", "RUNNING"].includes(activeRun.status) ? (
                  <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
                ) : (
                  <CheckCircle2 className="w-4 h-4 text-emerald-400" />
                )}
                <span className="font-mono text-white">
                  {activeRun.name}: {activeRun.status}
                </span>
              </div>
              {activeRun.overall_score !== null && activeRun.overall_score !== undefined && (
                <span className="font-mono font-bold text-emerald-400">
                  {(activeRun.overall_score * 100).toFixed(1)}%
                </span>
              )}
            </div>
          )}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-3.5 py-2 rounded-lg bg-slate-800 text-slate-300 hover:bg-slate-700"
            >
              Close
            </button>
            <button
              type="submit"
              disabled={submitting}
              className="flex items-center gap-2 px-4 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white font-semibold"
            >
              {submitting ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Play className="w-3.5 h-3.5" />}
              <span>{submitting ? "Running..." : "Enqueue Run"}</span>
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};

