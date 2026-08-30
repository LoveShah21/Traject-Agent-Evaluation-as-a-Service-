"use client";

import React, { useEffect, useState } from "react";
import { Sidebar, NavTab } from "@/components/Sidebar";
import { Header } from "@/components/Header";
import { OverviewView } from "@/components/OverviewView";
import { SessionExplorerView } from "@/components/SessionExplorerView";
import { RunComparisonView } from "@/components/RunComparisonView";
import { RegressionAlertsView } from "@/components/RegressionAlertsView";
import { DatasetsView } from "@/components/DatasetsView";
import { EvaluatorsView } from "@/components/EvaluatorsView";
import {
  api,
  TraceRecord,
  SessionRecord,
  EvaluationRunRecord,
  RegressionEventRecord,
  DatasetRecord,
} from "@/lib/api";

export default function DashboardPage() {
  const [activeTab, setActiveTab] = useState<NavTab>("overview");
  const [traces, setTraces] = useState<TraceRecord[]>([]);
  const [sessions, setSessions] = useState<SessionRecord[]>([]);
  const [runs, setRuns] = useState<EvaluationRunRecord[]>([]);
  const [regressions, setRegressions] = useState<RegressionEventRecord[]>([]);
  const [datasets, setDatasets] = useState<DatasetRecord[]>([]);
  const [isRefreshing, setIsRefreshing] = useState(false);

  const loadData = async () => {
    setIsRefreshing(true);
    try {
      const [fetchedTraces, fetchedSessions, fetchedRuns, fetchedRegs, fetchedDatasets] =
        await Promise.all([
          api.getTraces(),
          api.getSessions(),
          api.getEvaluationRuns(),
          api.getRegressions(),
          api.getDatasets(),
        ]);

      setTraces(fetchedTraces);
      setSessions(fetchedSessions);
      setRuns(fetchedRuns);
      setRegressions(fetchedRegs);
      setDatasets(fetchedDatasets);
    } catch (err) {
      console.error("Error loading dashboard data:", err);
    } finally {
      setIsRefreshing(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  return (
    <div className="min-h-screen bg-[#090d16] text-slate-100 flex">
      {/* Sidebar Navigation */}
      <Sidebar
        activeTab={activeTab}
        setActiveTab={setActiveTab}
        alertCount={regressions.filter((r) => !r.acknowledged).length}
      />

      {/* Main Content Area */}
      <div className="flex-1 ml-64 flex flex-col min-w-0">
        <Header
          onRefresh={loadData}
          isRefreshing={isRefreshing}
          onTriggerRun={() => setActiveTab("comparison")}
        />

        <main className="flex-1 p-8 max-w-7xl w-full mx-auto">
          {activeTab === "overview" && (
            <OverviewView
              traces={traces}
              runs={runs}
              regressions={regressions}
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
              onRefresh={loadData}
            />
          )}

          {activeTab === "datasets" && (
            <DatasetsView datasets={datasets} />
          )}

          {activeTab === "evaluators" && (
            <EvaluatorsView />
          )}
        </main>
      </div>
    </div>
  );
}
