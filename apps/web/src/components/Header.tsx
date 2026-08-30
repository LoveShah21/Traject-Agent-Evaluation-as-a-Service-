"use client";

import React from "react";
import { FolderGit2, Bot, Play, Sparkles, RefreshCw } from "lucide-react";

interface HeaderProps {
  onTriggerRun?: () => void;
  onRefresh?: () => void;
  isRefreshing?: boolean;
}

export const Header: React.FC<HeaderProps> = ({ onTriggerRun, onRefresh, isRefreshing }) => {
  return (
    <header className="h-16 border-b border-slate-800/80 bg-[#090d16]/80 backdrop-blur-md sticky top-0 z-20 px-8 flex items-center justify-between">
      <div className="flex items-center gap-4">
        {/* Project Selector Badge */}
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs">
          <FolderGit2 className="w-3.5 h-3.5 text-indigo-400" />
          <span className="text-slate-400 font-medium">Project:</span>
          <span className="text-slate-200 font-semibold">default-project</span>
        </div>

        {/* Agent Version Badge */}
        <div className="flex items-center gap-2 px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-800 text-xs">
          <Bot className="w-3.5 h-3.5 text-emerald-400" />
          <span className="text-slate-400 font-medium">Agent:</span>
          <span className="text-slate-200 font-semibold">traject-reference-agent (v1.0.0)</span>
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
