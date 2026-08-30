"use client";

import React from "react";
import {
  Activity,
  Layers,
  GitCompare,
  AlertTriangle,
  Database,
  Sliders,
  Terminal,
  ShieldCheck,
} from "lucide-react";

export type NavTab = "overview" | "sessions" | "comparison" | "regressions" | "datasets" | "evaluators";

interface SidebarProps {
  activeTab: NavTab;
  setActiveTab: (tab: NavTab) => void;
  alertCount?: number;
}

export const Sidebar: React.FC<SidebarProps> = ({ activeTab, setActiveTab, alertCount = 1 }) => {
  const navItems = [
    { id: "overview", label: "Overview", icon: Activity },
    { id: "sessions", label: "Session Explorer", icon: Layers },
    { id: "comparison", label: "Run Comparison", icon: GitCompare },
    { id: "regressions", label: "Regression & SPC", icon: AlertTriangle, badge: alertCount },
    { id: "datasets", label: "Golden Datasets", icon: Database },
    { id: "evaluators", label: "Evaluators Registry", icon: Sliders },
  ];

  return (
    <aside className="w-64 border-r border-slate-800/80 bg-[#0c121e]/90 flex flex-col justify-between h-screen fixed left-0 top-0 z-30 select-none">
      <div>
        {/* Brand Header */}
        <div className="px-6 py-5 flex items-center gap-3 border-b border-slate-800/60">
          <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-indigo-500 to-purple-600 flex items-center justify-center shadow-lg shadow-indigo-500/20">
            <Terminal className="w-4 h-4 text-white" />
          </div>
          <div>
            <div className="font-bold text-sm tracking-tight text-white flex items-center gap-1.5">
              TRAJECT
              <span className="text-[10px] uppercase font-mono px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-400 border border-indigo-500/20">
                v1.2
              </span>
            </div>
            <div className="text-[11px] text-slate-400">Agent Eval-as-a-Service</div>
          </div>
        </div>

        {/* Navigation Items */}
        <nav className="p-3 space-y-1">
          {navItems.map((item) => {
            const Icon = item.icon;
            const isActive = activeTab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setActiveTab(item.id as NavTab)}
                className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-xs font-medium transition-all ${
                  isActive
                    ? "bg-indigo-600/15 text-indigo-300 border border-indigo-500/30 shadow-sm"
                    : "text-slate-400 hover:text-slate-200 hover:bg-slate-800/40"
                }`}
              >
                <div className="flex items-center gap-2.5">
                  <Icon className={`w-4 h-4 ${isActive ? "text-indigo-400" : "text-slate-400"}`} />
                  <span>{item.label}</span>
                </div>
                {item.badge ? (
                  <span className="px-1.5 py-0.5 rounded-full text-[10px] font-semibold bg-rose-500/20 text-rose-300 border border-rose-500/30">
                    {item.badge}
                  </span>
                ) : null}
              </button>
            );
          })}
        </nav>
      </div>

      {/* System Status Footer */}
      <div className="p-4 m-3 rounded-xl glass-panel border-slate-800/80">
        <div className="flex items-center justify-between mb-2">
          <div className="flex items-center gap-1.5 text-xs text-slate-300 font-medium">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-400" />
            <span>Trace Ingest Active</span>
          </div>
          <div className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
        </div>
        <div className="text-[11px] text-slate-400 font-mono">
          ClickHouse + OTel OTLP
        </div>
      </div>
    </aside>
  );
};
