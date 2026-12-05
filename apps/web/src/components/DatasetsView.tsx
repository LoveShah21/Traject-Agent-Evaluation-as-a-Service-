"use client";

import React, { useEffect, useState } from "react";
import { Database, Plus, Hash, Layers } from "lucide-react";
import {
  DatasetCaseRecord,
  DatasetRecord,
  DatasetVersionRecord,
  api,
} from "@/lib/api";

interface DatasetsViewProps {
  projectId: string;
  datasets: DatasetRecord[];
  onRefresh: () => void;
}

export const DatasetsView: React.FC<DatasetsViewProps> = ({
  projectId,
  datasets,
  onRefresh,
}) => {
  const [selectedDatasetId, setSelectedDatasetId] = useState<string>("");
  const [versions, setVersions] = useState<DatasetVersionRecord[]>([]);
  const [selectedVersionId, setSelectedVersionId] = useState<string>("");
  const [cases, setCases] = useState<DatasetCaseRecord[]>([]);

  const [showNewDataset, setShowNewDataset] = useState(false);
  const [dsName, setDsName] = useState("");
  const [dsDesc, setDsDesc] = useState("");

  const [showNewVersion, setShowNewVersion] = useState(false);
  const [caseKey, setCaseKey] = useState("");
  const [caseInput, setCaseInput] = useState("");
  const [caseExpectedOutput, setCaseExpectedOutput] = useState("");
  const [caseTools, setCaseTools] = useState("");
  const [formError, setFormError] = useState<string | null>(null);

  useEffect(() => {
    if (!selectedDatasetId && datasets.length > 0) {
      setSelectedDatasetId(datasets[0].id);
    }
  }, [datasets, selectedDatasetId]);

  useEffect(() => {
    if (!selectedDatasetId) {
      setVersions([]);
      setSelectedVersionId("");
      return;
    }
    api
      .getDatasetVersions(selectedDatasetId)
      .then((vers) => {
        setVersions(vers);
        setSelectedVersionId(vers[0]?.id || "");
      })
      .catch(() => {
        setVersions([]);
        setSelectedVersionId("");
      });
  }, [selectedDatasetId]);

  useEffect(() => {
    if (!selectedVersionId) {
      setCases([]);
      return;
    }
    api
      .getDatasetVersionCases(selectedVersionId)
      .then((c) => setCases(c))
      .catch(() => setCases([]));
  }, [selectedVersionId]);

  const handleCreateDataset = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    if (!projectId || !dsName.trim()) {
      setFormError("Dataset name is required.");
      return;
    }
    try {
      const created = await api.createDataset(projectId, dsName.trim(), dsDesc.trim() || undefined);
      setDsName("");
      setDsDesc("");
      setShowNewDataset(false);
      setSelectedDatasetId(created.id);
      onRefresh();
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to create dataset");
    }
  };

  const handleCreateVersion = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError(null);
    if (!selectedDatasetId || !caseKey.trim() || !caseInput.trim()) {
      setFormError("Case key and input are required.");
      return;
    }
    const nextVersion = (versions[0]?.version || 0) + 1;
    const trajectory = caseTools
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean)
      .map((tool) => ({ tool }));

    try {
      const createdVer = await api.createDatasetVersion(selectedDatasetId, nextVersion, [
        {
          case_key: caseKey.trim(),
          input: caseInput.trim(),
          expected_output: caseExpectedOutput.trim() || undefined,
          expected_trajectory: trajectory.length > 0 ? trajectory : undefined,
        },
      ]);
      setCaseKey("");
      setCaseInput("");
      setCaseExpectedOutput("");
      setCaseTools("");
      setShowNewVersion(false);
      const updatedVersions = await api.getDatasetVersions(selectedDatasetId);
      setVersions(updatedVersions);
      setSelectedVersionId(createdVer.id);
    } catch (err) {
      setFormError(err instanceof Error ? err.message : "Failed to create dataset version");
    }
  };

  const selectedVersion = versions.find((v) => v.id === selectedVersionId);

  return (
    <div className="space-y-6">
      <div className="p-6 rounded-2xl glass-panel flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-indigo-500/10 text-indigo-400">
            <Database className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-white tracking-tight">Golden Evaluation Datasets</h2>
            <p className="text-xs text-slate-400">
              Immutable versioned benchmark suites with SHA-256 manifest hashing
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {selectedDatasetId && (
            <button
              onClick={() => setShowNewVersion((v) => !v)}
              className="flex items-center gap-2 px-3.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-white text-xs font-semibold transition-all"
            >
              <Layers className="w-3.5 h-3.5" />
              <span>New Version</span>
            </button>
          )}
          <button
            onClick={() => setShowNewDataset((v) => !v)}
            className="flex items-center gap-2 px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold shadow transition-all"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>New Dataset</span>
          </button>
        </div>
      </div>

      {formError && (
        <div className="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-xs text-rose-300">
          {formError}
        </div>
      )}

      {showNewDataset && (
        <form onSubmit={handleCreateDataset} className="p-5 rounded-2xl glass-panel space-y-3 text-xs">
          <div className="font-bold text-white">Create Golden Dataset</div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <input
              value={dsName}
              onChange={(e) => setDsName(e.target.value)}
              placeholder="Dataset Name (e.g. Booking Suite)"
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
            <input
              value={dsDesc}
              onChange={(e) => setDsDesc(e.target.value)}
              placeholder="Description (optional)"
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowNewDataset(false)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300">
              Cancel
            </button>
            <button type="submit" className="px-4 py-1.5 rounded-lg bg-indigo-600 text-white font-semibold">
              Create Dataset
            </button>
          </div>
        </form>
      )}

      {showNewVersion && selectedDatasetId && (
        <form onSubmit={handleCreateVersion} className="p-5 rounded-2xl glass-panel space-y-3 text-xs">
          <div className="font-bold text-white">Publish Dataset Version v{(versions[0]?.version || 0) + 1}</div>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            <input
              value={caseKey}
              onChange={(e) => setCaseKey(e.target.value)}
              placeholder="Case Key (e.g. case_001)"
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
            <input
              value={caseTools}
              onChange={(e) => setCaseTools(e.target.value)}
              placeholder="Expected Tools CSV (e.g. web_search, retrieval, calculator)"
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
            <input
              value={caseInput}
              onChange={(e) => setCaseInput(e.target.value)}
              placeholder="Prompt / Task Input"
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
            <input
              value={caseExpectedOutput}
              onChange={(e) => setCaseExpectedOutput(e.target.value)}
              placeholder="Expected Output (optional)"
              className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-white"
            />
          </div>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => setShowNewVersion(false)} className="px-3 py-1.5 rounded-lg bg-slate-800 text-slate-300">
              Cancel
            </button>
            <button type="submit" className="px-4 py-1.5 rounded-lg bg-indigo-600 text-white font-semibold">
              Publish Version
            </button>
          </div>
        </form>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-4 rounded-2xl glass-panel p-4 space-y-3">
          <div className="text-xs font-bold uppercase tracking-wider text-slate-400 px-2">
            Dataset Registry ({datasets.length})
          </div>

          <div className="space-y-2">
            {datasets.length === 0 ? (
              <div className="p-6 text-center text-xs text-slate-500">
                No datasets created yet.
              </div>
            ) : (
              datasets.map((ds) => {
                const isSelected = ds.id === selectedDatasetId;
                return (
                  <button
                    key={ds.id}
                    onClick={() => setSelectedDatasetId(ds.id)}
                    className={`w-full text-left p-3.5 rounded-xl border transition-all ${isSelected
                        ? "bg-indigo-600/15 border-indigo-500/40 text-white shadow-sm"
                        : "bg-slate-900/40 border-slate-800/80 hover:bg-slate-800/40 text-slate-300"
                      }`}
                  >
                    <div className="font-bold text-xs">{ds.name}</div>
                    <div className="text-[11px] text-slate-400 mt-1">
                      {ds.description || "No description"}
                    </div>
                  </button>
                );
              })
            )}
          </div>
        </div>

        <div className="lg:col-span-8 rounded-2xl glass-panel p-6 space-y-4">
          <div className="flex items-center justify-between border-b border-slate-800 pb-3">
            <div className="flex items-center gap-3">
              <h3 className="text-sm font-bold text-white">Golden Test Cases</h3>
              {versions.length > 0 && (
                <select
                  value={selectedVersionId}
                  onChange={(e) => setSelectedVersionId(e.target.value)}
                  className="bg-slate-900 border border-slate-700 text-indigo-300 font-mono text-xs px-2.5 py-1 rounded-lg"
                >
                  {versions.map((v) => (
                    <option key={v.id} value={v.id}>
                      v{v.version} ({v.case_count ?? 0} cases)
                    </option>
                  ))}
                </select>
              )}
            </div>
            {selectedVersion?.manifest_hash && (
              <span className="text-[11px] font-mono text-slate-400 flex items-center gap-1">
                <Hash className="w-3 h-3 text-indigo-400" />
                {selectedVersion.manifest_hash.slice(0, 12)}...
              </span>
            )}
          </div>

          <div className="space-y-4">
            {cases.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-500">
                No cases in this dataset version.
              </div>
            ) : (
              cases.map((c) => (
                <div key={c.id} className="p-4 rounded-xl bg-slate-900/50 border border-slate-800 space-y-2 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="font-mono font-bold text-indigo-300">{c.case_key}</span>
                    <button
                      type="button"
                      onClick={async () => {
                        const currentVerified = Boolean(c.labels?.human_verified);
                        const updated = await api.updateDatasetCaseLabels(
                          selectedVersionId,
                          c.id,
                          { ...(c.labels || {}), human_verified: !currentVerified },
                          { ...(c.annotator_metadata || {}), updated_from: "dashboard" },
                        );
                        setCases((prev) => prev.map((item) => (item.id === c.id ? updated : item)));
                      }}
                      className={`px-2 py-0.5 rounded text-[10px] font-semibold border transition-colors ${
                        c.labels?.human_verified
                          ? "bg-emerald-500/15 border-emerald-500/40 text-emerald-300"
                          : "bg-slate-800 border-slate-700 text-slate-300 hover:bg-slate-700"
                      }`}
                    >
                      {c.labels?.human_verified ? "Human Verified" : "Mark Verified"}
                    </button>
                  </div>
                  <div className="text-slate-300">
                    <span className="text-slate-500">Input:</span> {c.input}
                  </div>
                  {c.expected_output && (
                    <div className="text-slate-300">
                      <span className="text-slate-500">Expected Output:</span> {c.expected_output}
                    </div>
                  )}
                  {c.expected_trajectory && c.expected_trajectory.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 pt-1">
                      {c.expected_trajectory.map((step, idx) => (
                        <span
                          key={idx}
                          className="px-2 py-0.5 rounded bg-slate-950 border border-slate-800 font-mono text-[10px] text-amber-300"
                        >
                          {step.tool}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
