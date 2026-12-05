"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Sidebar, NavTab } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { OverviewView } from "@/components/OverviewView";
import { SessionExplorerView } from "@/components/SessionExplorerView";
import { RunComparisonView } from "@/components/RunComparisonView";
import { RegressionAlertsView } from "@/components/RegressionAlertsView";
import { DatasetsView } from "@/components/DatasetsView";
import { EvaluatorsView } from "@/components/EvaluatorsView";
import { TriggerRunModal } from "@/components/TriggerRunModal";
import {
  api,
  AgentRecord,
  AgentVersionRecord,
  DatasetRecord,
  EvaluationRunRecord,
  EvaluatorRecord,
  ProjectRecord,
  RegressionEventRecord,
  ScoreHistoryResponse,
  SessionRecord,
  TraceRecord,
} from "@/lib/api";

export default function DashboardPage() {
  const [activeTab, setActiveTab] = useState<NavTab>("overview");
  const [projects, setProjects] = useState<ProjectRecord[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [agents, setAgents] = useState<AgentRecord[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState<string>("");
  const [agentVersions, setAgentVersions] = useState<AgentVersionRecord[]>([]);
  const [selectedAgentVersionId, setSelectedAgentVersionId] = useState<string>("");

  const [traces, setTraces] = useState<TraceRecord[]>([]);
  const [sessions, setSessions] = useState<SessionRecord[]>([]);
  const [runs, setRuns] = useState<EvaluationRunRecord[]>([]);
  const [regressions, setRegressions] = useState<RegressionEventRecord[]>([]);
  const [datasets, setDatasets] = useState<DatasetRecord[]>([]);
  const [evaluators, setEvaluators] = useState<EvaluatorRecord[]>([]);
  const [scoreHistory, setScoreHistory] = useState<ScoreHistoryResponse | null>(null);
  const [isRefreshing, setIsRefreshing] = useState(false);
  const [showTriggerModal, setShowTriggerModal] = useState(false);
  const [authChecked, setAuthChecked] = useState(false);
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [passcode, setPasscode] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/auth/session", { cache: "no-store" })
      .then((res) => {
        setIsAuthenticated(res.ok);
        setAuthChecked(true);
      })
      .catch(() => {
        setIsAuthenticated(false);
        setAuthChecked(true);
      });
  }, []);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setAuthError(null);
    const res = await fetch("/api/auth/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ passcode }),
    });
    if (res.ok) {
      setIsAuthenticated(true);
      setPasscode("");
    } else {
      setAuthError("Invalid dashboard passcode.");
    }
  };

  useEffect(() => {
    if (!isAuthenticated) return;
    api
      .getProjects()
      .then((projs) => {
        setProjects(projs);
        if (projs.length > 0) {
          setSelectedProjectId((prev) => prev || projs[0].id);
        }
      })
      .catch((err) => console.error("Error loading projects:", err));
  }, [isAuthenticated]);

  useEffect(() => {
    if (!selectedProjectId) return;
    api
      .getAgents(selectedProjectId)
      .then((agList) => {
        setAgents(agList);
        setSelectedAgentId(agList[0]?.id || "");
        setSelectedAgentVersionId("");
      })
      .catch(() => {
        setAgents([]);
        setSelectedAgentId("");
      });
  }, [selectedProjectId]);

  useEffect(() => {
    if (!selectedAgentId) {
      setAgentVersions([]);
      setSelectedAgentVersionId("");
      return;
    }
    api
      .getAgentVersions(selectedAgentId)
      .then((vers) => {
        setAgentVersions(vers);
        setSelectedAgentVersionId("");
      })
      .catch(() => setAgentVersions([]));
  }, [selectedAgentId]);

  const loadData = useCallback(async () => {
    if (!selectedProjectId) return;
    setIsRefreshing(true);
    try {
      const avFilter = selectedAgentVersionId || undefined;
      const [
        fetchedTraces,
        fetchedSessions,
        fetchedRuns,
        fetchedRegs,
        fetchedDatasets,
        fetchedEvaluators,
        fetchedHistory,
      ] = await Promise.all([
        api.getTraces(selectedProjectId, avFilter),
        api.getSessions(selectedProjectId, avFilter),
        api.getEvaluationRuns(selectedProjectId, avFilter),
        api.getRegressions(selectedProjectId),
        api.getDatasets(selectedProjectId),
        api.getEvaluators(selectedProjectId),
        api.getScoreHistory(selectedProjectId, avFilter),
      ]);

      setTraces(fetchedTraces);
      setSessions(fetchedSessions);
      setRuns(fetchedRuns);
      setRegressions(fetchedRegs);
      setDatasets(fetchedDatasets);
      setEvaluators(fetchedEvaluators);
      setScoreHistory(fetchedHistory);
    } catch (err) {
      console.error("Error loading dashboard data:", err);
    } finally {
      setIsRefreshing(false);
    }
  }, [selectedProjectId, selectedAgentVersionId]);

  useEffect(() => {
    if (isAuthenticated) {
      loadData();
    }
  }, [isAuthenticated, loadData]);

  if (!authChecked) {
    return (
      <div className="min-h-screen bg-[#090d16] text-slate-300 flex items-center justify-center text-sm">
        Checking dashboard session...
      </div>
    );
  }

  if (!isAuthenticated) {
    return (
      <div className="min-h-screen bg-[#090d16] text-slate-100 flex items-center justify-center p-6">
        <form
          onSubmit={handleLogin}
          className="w-full max-w-sm rounded-2xl border border-slate-800 bg-slate-900/80 p-6 space-y-4 shadow-xl"
        >
          <div className="space-y-1">
            <h1 className="text-lg font-bold text-white">Traject Dashboard</h1>
            <p className="text-xs text-slate-400">
              Sign in to access evaluation runs, traces, and regression alerts.
            </p>
          </div>
          {authError && (
            <div className="rounded-lg bg-rose-500/10 border border-rose-500/30 px-3 py-2 text-xs text-rose-300">
              {authError}
            </div>
          )}
          <div className="space-y-1.5">
            <label htmlFor="dashboard-passcode" className="text-xs font-medium text-slate-300">
              Dashboard Passcode
            </label>
            <input
              id="dashboard-passcode"
              type="password"
              value={passcode}
              onChange={(e) => setPasscode(e.target.value)}
              placeholder="Enter passcode"
              className="w-full rounded-lg bg-slate-950 border border-slate-700 px-3 py-2 text-sm text-white focus:outline-none focus:border-indigo-500"
            />
          </div>
          <button
            type="submit"
            className="w-full rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold py-2 transition-colors"
          >
            Sign In
          </button>
        </form>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 flex">
      <Sidebar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        alertCount={regressions.filter((r) => !r.acknowledged).length}
      />

      <div className="flex-1 ml-64 flex flex-col min-w-0">
        <Header
          projects={projects}
          selectedProjectId={selectedProjectId}
          onSelectProject={setSelectedProjectId}
          agents={agents}
          selectedAgentId={selectedAgentId}
          onSelectAgent={setSelectedAgentId}
          agentVersions={agentVersions}
          selectedAgentVersionId={selectedAgentVersionId}
          onSelectAgentVersion={setSelectedAgentVersionId}
          onRefresh={loadData}
          isRefreshing={isRefreshing}
          onTriggerRun={() => setShowTriggerModal(true)}
        />

        <main className="flex-1 p-8 max-w-7xl w-full mx-auto">
          {activeTab === "overview" && (
            <OverviewView
              traces={traces}
              sessions={sessions}
              runs={runs}
              regressions={regressions}
              scoreHistory={scoreHistory}
              onNavigateTab={setActiveTab}
            />
          )}

          {activeTab === "sessions" && (
            <SessionExplorerView sessions={sessions} />
          )}

          {activeTab === "comparison" && (
            <RunComparisonView runs={runs} />
          )}

          {activeTab === "regressions" && (
            <RegressionAlertsView
              regressions={regressions}
              scoreHistory={scoreHistory}
              onRefresh={loadData}
            />
          )}

          {activeTab === "datasets" && (
            <DatasetsView
              projectId={selectedProjectId}
              datasets={datasets}
              onRefresh={loadData}
            />
          )}

          {activeTab === "evaluators" && (
            <EvaluatorsView evaluators={evaluators} />
          )}
        </main>
      </div>

      <TriggerRunModal
        isOpen={showTriggerModal}
        onClose={() => setShowTriggerModal(false)}
        projectId={selectedProjectId}
        agentVersions={agentVersions}
        selectedAgentVersionId={selectedAgentVersionId}
        datasets={datasets}
        runs={runs}
        onCompleted={loadData}
      />
    </div>
  );
}
