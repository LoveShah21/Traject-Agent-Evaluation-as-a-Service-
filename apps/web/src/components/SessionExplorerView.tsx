"use client";

import React, { useState } from "react";
import {
  Layers,
  Search,
  Wrench,
  Cpu,
  Database,
  AlertCircle,
  Clock,
  ChevronRight,
  ChevronDown,
  Copy,
  Check,
} from "lucide-react";
import { SessionRecord } from "@/lib/api";

interface SessionExplorerViewProps {
  sessions: SessionRecord[];
}

export const SessionExplorerView: React.FC<SessionExplorerViewProps> = ({ sessions }) => {
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(
    sessions.length > 0 ? sessions[0].id : null
  );
  const [copiedHash, setCopiedHash] = useState(false);
  const [expandedSpanIds, setExpandedSpanIds] = useState<Record<string, boolean>>({});

  const selectedSession = sessions.find((s) => s.id === selectedSessionId) || sessions[0];

  const toggleExpand = (spanId: string) => {
    setExpandedSpanIds((prev) => ({ ...prev, [spanId]: !prev[spanId] }));
  };

  // trajectory_hash is nullable until session reconstruction completes.
  const handleCopyHash = (hash: string | null) => {
    if (!hash) return;
    navigator.clipboard.writeText(hash);
    setCopiedHash(true);
    setTimeout(() => setCopiedHash(false), 2000);
  };

  const getEventIcon = (eventType: string) => {
    switch (eventType) {
      case "TOOL_CALL":
        return <Wrench className="w-3.5 h-3.5 text-amber-400" />;
      case "LLM_CALL":
        return <Cpu className="w-3.5 h-3.5 text-indigo-400" />;
      case "RETRIEVAL":
        return <Database className="w-3.5 h-3.5 text-blue-400" />;
      case "ERROR":
        return <AlertCircle className="w-3.5 h-3.5 text-rose-400" />;
      default:
        return <Layers className="w-3.5 h-3.5 text-emerald-400" />;
    }
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6 h-[calc(100vh-140px)]">
      {/* Left Column: Sessions List (4 Cols) */}
      <div className="lg:col-span-4 rounded-2xl glass-panel p-4 flex flex-col h-full">
        <div className="flex items-center justify-between mb-3 px-2">
          <div className="flex items-center gap-2 text-xs font-bold text-white uppercase tracking-wider">
            <Layers className="w-4 h-4 text-indigo-400" />
            <span>Agent Sessions ({sessions.length})</span>
          </div>
        </div>

        <div className="overflow-y-auto space-y-2 flex-1 pr-1">
          {sessions.length > 0 ? (
            sessions.map((session) => {
              const isSelected = session.id === selectedSession?.id;
              return (
                <button
                  key={session.id}
                  onClick={() => setSelectedSessionId(session.id)}
                  className={`w-full text-left p-3.5 rounded-xl border transition-all ${
                    isSelected
                      ? "bg-indigo-600/15 border-indigo-500/40 shadow-sm text-white"
                      : "bg-slate-900/40 border-slate-800/80 hover:bg-slate-800/40 text-slate-300"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs font-semibold text-slate-200">
                      {session.id.slice(0, 13)}...
                    </span>
                    <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-slate-800 text-emerald-400 border border-slate-700">
                      {session.status}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-400 font-mono mt-2 truncate">
                    Hash: {session.trajectory_hash ? `${session.trajectory_hash.slice(0, 16)}...` : "reconstructing"}
                  </div>
                  <div className="text-[10px] text-slate-500 mt-1 flex items-center gap-1">
                    <Clock className="w-3 h-3" />
                    <span>{session.started_at ? new Date(session.started_at).toLocaleTimeString() : "Just now"}</span>
                  </div>
                </button>
              );
            })
          ) : (
            <div className="p-6 text-center text-xs text-slate-500">
              No sessions available. Ingest traces to view reconstructed DAGs.
            </div>
          )}
        </div>
      </div>

      {/* Right Column: Interactive DAG & Timeline Drilldown (8 Cols) */}
      <div className="lg:col-span-8 rounded-2xl glass-panel p-6 flex flex-col h-full overflow-hidden">
        {selectedSession ? (
          <>
            {/* Session Metadata Header */}
            <div className="border-b border-slate-800 pb-4 mb-4 flex items-center justify-between">
              <div>
                <h2 className="text-sm font-bold text-white flex items-center gap-2">
                  <span>Session Timeline & DAG Tree</span>
                  <span className="font-mono text-xs text-slate-400">({selectedSession.id})</span>
                </h2>
                <div className="flex items-center gap-3 mt-1.5 text-xs text-slate-400">
                  <div className="flex items-center gap-1">
                    <span className="text-slate-500 font-medium">Trajectory Hash:</span>
                    <span className="font-mono text-[11px] text-indigo-300 bg-indigo-500/10 px-2 py-0.5 rounded border border-indigo-500/20">
                      {selectedSession.trajectory_hash || "hash-pending"}
                    </span>
                    <button
                      onClick={() => handleCopyHash(selectedSession.trajectory_hash)}
                      className="p-1 text-slate-400 hover:text-slate-200"
                      title="Copy SHA-256 Hash"
                    >
                      {copiedHash ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5" />}
                    </button>
                  </div>
                </div>
              </div>
            </div>

            {/* Reconstructed Canonical Timeline Tree */}
            <div className="overflow-y-auto flex-1 space-y-3 pr-2">
              {selectedSession.trajectory?.events && selectedSession.trajectory.events.length > 0 ? (
                selectedSession.trajectory.events.map((event, idx) => {
                  const isExpanded = expandedSpanIds[event.span_id] ?? false;
                  return (
                    <div
                      key={event.span_id || idx}
                      className="rounded-xl border border-slate-800/80 bg-slate-900/50 p-4 transition-all"
                    >
                      <div
                        onClick={() => toggleExpand(event.span_id)}
                        className="flex items-center justify-between cursor-pointer select-none"
                      >
                        <div className="flex items-center gap-3">
                          <div className="p-2 rounded-lg bg-slate-800 border border-slate-700">
                            {getEventIcon(event.event_type)}
                          </div>
                          <div>
                            <div className="text-xs font-bold text-slate-200 flex items-center gap-2">
                              <span>{event.name}</span>
                              {event.tool_name && (
                                <span className="font-mono text-[10px] text-amber-300 px-1.5 py-0.5 rounded bg-amber-500/10 border border-amber-500/20">
                                  tool: {event.tool_name}
                                </span>
                              )}
                            </div>
                            <div className="text-[10px] font-mono text-slate-500 mt-0.5">
                              Span: {event.span_id} {event.parent_span_id ? `| Parent: ${event.parent_span_id}` : "(Root Node)"}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-3">
                          <span className="text-[10px] font-mono text-slate-400">
                            {event.event_type}
                          </span>
                          {isExpanded ? (
                            <ChevronDown className="w-4 h-4 text-slate-400" />
                          ) : (
                            <ChevronRight className="w-4 h-4 text-slate-400" />
                          )}
                        </div>
                      </div>

                      {/* Expandable JSON payload drilldown */}
                      {isExpanded && (
                        <div className="mt-3 pt-3 border-t border-slate-800/60 space-y-2 text-xs">
                          {event.arguments && (
                            <div>
                              <div className="text-[10px] font-semibold uppercase text-slate-400 mb-1">
                                Arguments
                              </div>
                              <pre className="p-2.5 rounded-lg bg-slate-950 border border-slate-800/80 text-[11px] font-mono text-slate-300 overflow-x-auto">
                                {JSON.stringify(event.arguments, null, 2)}
                              </pre>
                            </div>
                          )}

                          {event.result && (
                            <div>
                              <div className="text-[10px] font-semibold uppercase text-slate-400 mb-1">
                                Result
                              </div>
                              <pre className="p-2.5 rounded-lg bg-slate-950 border border-slate-800/80 text-[11px] font-mono text-emerald-300 overflow-x-auto">
                                {JSON.stringify(event.result, null, 2)}
                              </pre>
                            </div>
                          )}

                          {event.error && (
                            <div>
                              <div className="text-[10px] font-semibold uppercase text-rose-400 mb-1">
                                Error Message
                              </div>
                              <pre className="p-2.5 rounded-lg bg-rose-950/30 border border-rose-800/40 text-[11px] font-mono text-rose-300">
                                {event.error}
                              </pre>
                            </div>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })
              ) : (
                <div className="p-12 text-center text-slate-500 text-xs">
                  Reconstructing canonical event trajectory from ClickHouse spans...
                </div>
              )}
            </div>
          </>
        ) : (
          <div className="p-12 text-center text-slate-500 text-xs">
            Select a session to explore its trajectory.
          </div>
        )}
      </div>
    </div>
  );
};
