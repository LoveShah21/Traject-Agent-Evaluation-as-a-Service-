"use client";

import React from "react";
import { FolderGit2, Bot, Play, RefreshCw } from "lucide-react";
import { AgentRecord, AgentVersionRecord, ProjectRecord } from "@/lib/api";

interface HeaderProps {
  projects: ProjectRecord[];
  selectedProjectId: string;
  onSelectProject: (id: string) => void;
  agents: AgentRecord[];
  selectedAgentId: string;
  onSelectAgent: (id: string) => void;
  agentVersions: AgentVersionRecord[];
  selectedAgentVersionId: string;
  onSelectAgentVersion: (id: string) => void;
  onTriggerRun?: () => void;
  onRefresh?: () => void;
  isRefreshing?: boolean;
}

export const Header: React.FC<HeaderProps> = ({
  projects,
  selectedProjectId,
  onSelectProject,
  agents,
  selectedAgentId,
  onSelectAgent,
  agentVersions,
  selectedAgentVersionId,
  onSelectAgentVersion,
  onTriggerRun,
  onRefresh,
  isRefreshing,
}) => {
  return (
    <header className="h-16 border-b border-slate-800/80 bg-[#090d16]/80 backdrop-blur-md sticky top-0 z-20 px-8 flex items-center justify-between gap-4">
      <div className="flex items-center gap-3 flex-wrap">
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs">
          <FolderGit2 className="w-3.5 h-3.5 text-indigo-400" />
          <span className="text-slate-400 font-medium">Project:</span>
          <select
            value={selectedProjectId}
            onChange={(e) => onSelectProject(e.target.value)}
            className="bg-transparent text-slate-200 font-semibold focus:outline-none"
          >
            {projects.length === 0 ? (
              <option value="">Loading...</option>
            ) : (
              projects.map((p) => (
                <option key={p.id} value={p.id} className="bg-slate-900">
                  {p.name}
                </option>
              ))
            )}
          </select>
        </div>

        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs">
          <Bot className="w-3.5 h-3.5 text-emerald-400" />
          <span className="text-slate-400 font-medium">Agent:</span>
          <select
            value={selectedAgentId}
            onChange={(e) => onSelectAgent(e.target.value)}
            className="bg-transparent text-slate-200 font-semibold focus:outline-none"
          >
            {agents.length === 0 ? (
              <option value="">All Agents</option>
            ) : (
              agents.map((a) => (
                <option key={a.id} value={a.id} className="bg-slate-900">
                  {a.name}
                </option>
              ))
            )}
          </select>
          {agentVersions.length > 0 && (
            <select
              value={selectedAgentVersionId}
              onChange={(e) => onSelectAgentVersion(e.target.value)}
              className="bg-slate-800/80 text-indigo-300 font-mono text-[11px] px-2 py-0.5 rounded focus:outline-none"
            >
              <option value="" className="bg-slate-900">All versions</option>
              {agentVersions.map((v) => (
                <option key={v.id} value={v.id} className="bg-slate-900">
                  {v.version}
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      <div className="flex items-center gap-3">
        <button
          onClick={onRefresh}
          className="p-2 rounded-lg bg-slate-900 hover:bg-slate-800 border border-slate-800 text-slate-300 transition-colors"
          title="Refresh Data"
        >
          <RefreshCw className={`w-4 h-4 ${isRefreshing ? "animate-spin text-indigo-400" : ""}`} />
        </button>

        <button
          onClick={onTriggerRun}
          className="flex items-center gap-2 px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold shadow-lg shadow-indigo-600/25 transition-all active:scale-95"
        >
          <Play className="w-3.5 h-3.5 fill-current" />
          <span>Trigger Eval Run</span>
        </button>
      </div>
    </header>
  );
};
