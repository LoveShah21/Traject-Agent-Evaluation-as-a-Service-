"use client";

import React, { useEffect, useState } from "react";
import {
  Layers,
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
import { SessionRecord, api } from "@/lib/api";

interface SessionExplorerViewProps {
  sessions: SessionRecord[];
}

export const SessionExplorerView: React.FC<SessionExplorerViewProps> = ({ sessions }) => {
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(
    sessions.length > 0 ? sessions[0].id : null
  );
  const [sessionDetail, setSessionDetail] = useState<SessionRecord | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [copiedHash, setCopiedHash] = useState(false);
  const [expandedSpanIds, setExpandedSpanIds] = useState<Record<string, boolean>>({});

  useEffect(() => {
    if (!selectedSessionId && sessions.length > 0) {
      setSelectedSessionId(sessions[0].id);
    }
  }, [sessions, selectedSessionId]);

  useEffect(() => {
    if (!selectedSessionId) {
      setSessionDetail(null);
      return;
    }
    setLoadingDetail(true);
    api
      .getSession(selectedSessionId)
      .then((detail) => setSessionDetail(detail))
      .catch(() => setSessionDetail(null))
      .finally(() => setLoadingDetail(false));
  }, [selectedSessionId]);

  const selectedSession = sessionDetail || sessions.find((s) => s.id === selectedSessionId) || sessions[0];

  const toggleExpand = (spanId: string) => {
    setExpandedSpanIds((prev) => ({ ...prev, [spanId]: !prev[spanId] }));
  };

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
                  className={`w-full text-left p-3.5 rounded-xl border transition-all ${isSelected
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
                    Hash: {session.trajectory_hash ? `${session.trajectory_hash.slice(0, 16)}...` : "pending"}
                  </div>
                  <div className="text-[10px] text-slate-500 mt-1 flex items-center gap-1">
                    <Clock className="w-3 h-3" />
                    <span>{session.started_at ? new Date(session.started_at).toLocaleString() : "—"}</span>
                  </div>
                </button>
              );
            })
          ) : (
            <div className="p-8 text-center text-slate-500 text-xs">
              No sessions ingested yet.
            </div>
          )}
        </div>
      </div>

      <div className="lg:col-span-8 rounded-2xl glass-panel p-6 flex flex-col h-full overflow-y-auto">
        {selectedSession ? (
          <div className="space-y-6">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-800 pb-4">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-bold text-white tracking-tight">
                    Session Trajectory Reconstruction
                  </h2>
                  <span className="px-2 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-500/20 text-emerald-300 border border-emerald-500/30">
                    {selectedSession.trajectory?.is_complete ? "COMPLETE" : loadingDetail ? "LOADING" : "PARTIAL"}
                  </span>
                </div>
                <p className="text-xs font-mono text-slate-400 mt-1">
                  Trace ID: <span className="text-indigo-400">{selectedSession.trace_id}</span>
                </p>
              </div>

              <button
                onClick={() => handleCopyHash(selectedSession.trajectory_hash)}
                className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 hover:bg-slate-800 text-xs font-mono text-slate-300 transition-colors"
              >
                {copiedHash ? <Check className="w-3.5 h-3.5 text-emerald-400" /> : <Copy className="w-3.5 h-3.5 text-slate-400" />}
                <span>
                  {selectedSession.trajectory_hash
                    ? `${selectedSession.trajectory_hash.slice(0, 10)}...`
                    : "no hash"}
                </span>
              </button>
            </div>

            <div className="space-y-3">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-400">
                Canonical Event Sequence ({selectedSession.trajectory?.events?.length || 0} events)
              </h3>

              <div className="relative pl-6 space-y-3 before:content-[''] before:absolute before:left-2.5 before:top-2 before:bottom-2 before:w-px before:bg-slate-800">
                {(selectedSession.trajectory?.events || []).map((ev, idx) => {
                  const isExpanded = !!expandedSpanIds[ev.span_id];
                  return (
                    <div
                      key={ev.event_id || idx}
                      className="relative p-3.5 rounded-xl bg-slate-900/60 border border-slate-800/80 hover:border-slate-700 transition-all"
                    >
                      <div className="absolute -left-[22px] top-4 w-3 h-3 rounded-full bg-slate-900 border-2 border-indigo-500" />

                      <div
                        className="flex items-center justify-between cursor-pointer"
                        onClick={() => toggleExpand(ev.span_id)}
                      >
                        <div className="flex items-center gap-2.5">
                          <div className="p-1.5 rounded-lg bg-slate-800/80">
                            {getEventIcon(ev.event_type)}
                          </div>
                          <div>
                            <div className="text-xs font-bold text-slate-200 flex items-center gap-2">
                              <span>{ev.name}</span>
                              {ev.tool_name && (
                                <span className="px-1.5 py-0.5 rounded bg-amber-500/10 text-amber-300 font-mono text-[10px]">
                                  {ev.tool_name}
                                </span>
                              )}
                            </div>
                            <div className="text-[10px] font-mono text-slate-500">
                              Span: {ev.span_id} · {ev.event_type}
                            </div>
                          </div>
                        </div>

                        <div className="flex items-center gap-2 text-slate-400">
                          {isExpanded ? <ChevronDown className="w-4 h-4" /> : <ChevronRight className="w-4 h-4" />}
                        </div>
                      </div>

                      {isExpanded && (() => {
                        const meta = (ev.metadata || {}) as Record<string, unknown>;
                        const hasArguments =
                          ev.arguments !== undefined &&
                          ev.arguments !== null &&
                          (typeof ev.arguments !== "object" ||
                            Array.isArray(ev.arguments) ||
                            Object.keys(ev.arguments as Record<string, unknown>).length > 0);
                        const promptOrInput =
                          typeof meta["llm.prompt"] === "string"
                            ? meta["llm.prompt"]
                            : typeof meta["input.text"] === "string"
                              ? meta["input.text"]
                              : null;
                        const outputOrResult =
                          ev.result !== undefined && ev.result !== null
                            ? ev.result
                            : typeof meta["llm.response"] === "string"
                              ? meta["llm.response"]
                              : typeof meta["output.text"] === "string"
                                ? meta["output.text"]
                                : null;
                        const modelName = typeof meta["gen_ai.request.model"] === "string" ? meta["gen_ai.request.model"] : null;
                        const tokensIn = ev.tokens_in ?? meta["gen_ai.usage.input_tokens"];
                        const tokensOut = ev.tokens_out ?? meta["gen_ai.usage.output_tokens"];
                        const promptHash = typeof meta["traject.prompt_hash"] === "string" ? meta["traject.prompt_hash"] : null;
                        return (
                          <div className="mt-3 pt-3 border-t border-slate-800/80 space-y-2 text-xs font-mono">
                            {(modelName || tokensIn !== undefined || tokensOut !== undefined || promptHash) && (
                              <div className="flex flex-wrap gap-2 text-[10px] text-slate-300">
                                {modelName && (
                                  <span className="px-2 py-0.5 rounded bg-indigo-500/10 border border-indigo-500/30 text-indigo-300">
                                    Model: {modelName}
                                  </span>
                                )}
                                {(tokensIn !== undefined || tokensOut !== undefined) && (
                                  <span className="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-300">
                                    Tokens: {String(tokensIn ?? 0)} in / {String(tokensOut ?? 0)} out
                                  </span>
                                )}
                                {promptHash && (
                                  <span className="px-2 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-300">
                                    Prompt: {promptHash}
                                  </span>
                                )}
                              </div>
                            )}
                            {hasArguments && (
                              <div>
                                <span className="text-slate-500 text-[10px] uppercase font-sans font-bold">Arguments:</span>
                                <pre className="mt-1 p-2 rounded-lg bg-slate-950 text-amber-300 overflow-x-auto text-[11px] whitespace-pre-wrap">
                                  {JSON.stringify(ev.arguments, null, 2)}
                                </pre>
                              </div>
                            )}
                            {promptOrInput && (
                              <div>
                                <span className="text-slate-500 text-[10px] uppercase font-sans font-bold">
                                  {ev.event_type === "LLM_CALL" ? "Prompt:" : "Input:"}
                                </span>
                                <pre className="mt-1 p-2 rounded-lg bg-slate-950 text-sky-300 overflow-x-auto text-[11px] whitespace-pre-wrap">
                                  {promptOrInput}
                                </pre>
                              </div>
                            )}
                            {outputOrResult !== null && (
                              <div>
                                <span className="text-slate-500 text-[10px] uppercase font-sans font-bold">
                                  {ev.event_type === "LLM_CALL" ? "Response:" : "Output / Result:"}
                                </span>
                                <pre className="mt-1 p-2 rounded-lg bg-slate-950 text-emerald-300 overflow-x-auto text-[11px] whitespace-pre-wrap">
                                  {typeof outputOrResult === "string" ? outputOrResult : JSON.stringify(outputOrResult, null, 2)}
                                </pre>
                              </div>
                            )}
                            {ev.error && (
                              <div>
                                <span className="text-rose-400 text-[10px] uppercase font-sans font-bold">Error:</span>
                                <pre className="mt-1 p-2 rounded-lg bg-rose-950/30 border border-rose-500/30 text-rose-300 text-[11px]">
                                  {ev.error}
                                </pre>
                              </div>
                            )}
                          </div>
                        );
                      })()}
                    </div>
                  );
                })}
              </div>
            </div>
          </div>
        ) : (
          <div className="h-full flex items-center justify-center text-slate-500 text-xs">
            Select a session from the left list to inspect its reconstructed trajectory.
          </div>
        )}
      </div>
    </div>
  );
};
