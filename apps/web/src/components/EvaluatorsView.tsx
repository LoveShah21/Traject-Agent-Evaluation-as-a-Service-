"use client";

import React from "react";
import { Sliders, Wrench, Cpu, ShieldCheck, CheckCircle2, Layers } from "lucide-react";
import { EvaluatorRecord } from "@/lib/api";

interface EvaluatorsViewProps {
  evaluators: EvaluatorRecord[];
}

export const EvaluatorsView: React.FC<EvaluatorsViewProps> = ({ evaluators }) => {
  const iconFor = (type: string) => {
    switch (type) {
      case "LLM_JUDGE":
        return { icon: Cpu, color: "text-purple-400", bg: "bg-purple-500/10" };
      case "COMPOSITE":
        return { icon: Layers, color: "text-indigo-400", bg: "bg-indigo-500/10" };
      default:
        return { icon: ShieldCheck, color: "text-emerald-400", bg: "bg-emerald-500/10" };
    }
  };

  return (
    <div className="space-y-6">
      <div className="p-6 rounded-2xl glass-panel flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-indigo-500/10 text-indigo-400">
            <Sliders className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-white tracking-tight">
              Evaluators Registry ({evaluators.length})
            </h2>
            <p className="text-xs text-slate-400">
              Live deterministic and model-graded evaluators registered for the selected project
            </p>
          </div>
        </div>
      </div>

      {evaluators.length === 0 ? (
        <div className="p-8 rounded-2xl glass-panel text-center text-xs text-slate-400">
          No evaluators found for this project.
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {evaluators.map((ev) => {
            const style = iconFor(ev.evaluator_type);
            const Icon = style.icon;
            return (
              <div
                key={ev.id}
                className="p-6 rounded-2xl glass-panel glass-panel-hover flex flex-col justify-between space-y-4"
              >
                <div>
                  <div className="flex items-center justify-between mb-3">
                    <div className={`p-2.5 rounded-xl ${style.bg} ${style.color}`}>
                      <Icon className="w-5 h-5" />
                    </div>
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                      {ev.evaluator_type}
                    </span>
                  </div>

                  <h3 className="text-sm font-bold text-white">{ev.name}</h3>
                  <p className="text-xs text-slate-400 mt-2 leading-relaxed">
                    {ev.description || "Registered evaluator"}
                  </p>
                </div>

                <div>
                  <div className="text-[10px] font-semibold uppercase text-slate-500 mb-1.5">
                    Published Versions ({ev.versions?.length || 0})
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {(ev.versions || []).map((v) => (
                      <span
                        key={v.id}
                        className="px-2 py-0.5 rounded bg-slate-900 border border-slate-800 text-[10px] font-mono text-slate-300"
                      >
                        v{v.version} ({v.code_ref || "custom"})
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
};
