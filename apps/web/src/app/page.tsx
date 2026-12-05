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

  useEffect(() => {
    api
      .getProjects()
      .then((projs) => {
        setProjects(projs);
        if (projs.length > 0) {
          setSelectedProjectId((prev) => prev || projs[0].id);
        }
      })
      .catch((err) => console.error("Error loading projects:", err));
  }, []);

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
    loadData();
  }, [loadData]);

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
