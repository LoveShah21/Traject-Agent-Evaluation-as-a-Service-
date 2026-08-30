"use client";

import React from "react";
import { Sliders, Wrench, Cpu, ShieldCheck, CheckCircle2, Layers } from "lucide-react";

export const EvaluatorsView: React.FC = () => {
  const evaluators = [
    {
      name: "Trajectory Matcher",
      type: "TRAJECTORY",
      description: "Compares observed tool sequences against expected golden trajectories using Exact, Partial, Semantic, or Constraint matching modes.",
      modes: ["EXACT", "PARTIAL", "SEMANTIC", "CONSTRAINT"],
      icon: Layers,
      color: "text-indigo-400",
      bg: "bg-indigo-500/10",
    },
    {
      name: "LLM-as-a-Judge",
      type: "LLM_JUDGE",
      description: "Model-graded evaluation scoring agent responses against multi-criteria rubrics (relevance, faithfulness, efficiency) with confidence bounds.",
      modes: ["Rubric Evaluation", "Confidence Scoring", "Structured Rationale"],
      icon: Cpu,
      color: "text-purple-400",
      bg: "bg-purple-500/10",
    },
    {
      name: "Safety & Policy Evaluator",
      type: "BUILTIN (FR-17)",
      description: "PRD FR-17 implementation scanning tool call arguments, LLM generations, and trajectories for prompt injection strings and disallowed tools.",
      modes: ["Prompt Injection Defense", "Disallowed Tool Detection", "Order Invariants"],
      icon: ShieldCheck,
      color: "text-emerald-400",
      bg: "bg-emerald-500/10",
    },
    {
      name: "Tool Correctness Evaluator",
      type: "BUILTIN",
      description: "Validates tool execution statuses and parameter schemas, catching runtime exceptions and malformed arguments.",
      modes: ["Schema Validation", "Runtime Exception Catching"],
      icon: Wrench,
      color: "text-amber-400",
      bg: "bg-amber-500/10",
    },
    {
      name: "Exact Match Evaluator",
      type: "BUILTIN",
      description: "Compares final agent output text against expected ground truth string or regex criteria.",
      modes: ["String Equivalence", "Regex Pattern Matching"],
      icon: CheckCircle2,
      color: "text-blue-400",
      bg: "bg-blue-500/10",
    },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="p-6 rounded-2xl glass-panel flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-indigo-500/10 text-indigo-400">
            <Sliders className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-white tracking-tight">Evaluators Registry</h2>
            <p className="text-xs text-slate-400">
              Deterministic and model-graded evaluators emitting typed structured evidence
            </p>
          </div>
        </div>
      </div>

      {/* Evaluator Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {evaluators.map((ev, i) => {
          const Icon = ev.icon;
          return (
            <div key={i} className="p-6 rounded-2xl glass-panel glass-panel-hover flex flex-col justify-between space-y-4">
              <div>
                <div className="flex items-center justify-between mb-3">
                  <div className={`p-2.5 rounded-xl ${ev.bg} ${ev.color}`}>
                    <Icon className="w-5 h-5" />
                  </div>
                  <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-800 text-slate-300 border border-slate-700">
                    {ev.type}
                  </span>
                </div>

                <h3 className="text-sm font-bold text-white">{ev.name}</h3>
                <p className="text-xs text-slate-400 mt-2 leading-relaxed">{ev.description}</p>
              </div>

              <div>
                <div className="text-[10px] font-semibold uppercase text-slate-500 mb-1.5">
                  Supported Features / Modes
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {ev.modes.map((m, mIdx) => (
                    <span
                      key={mIdx}
                      className="px-2 py-0.5 rounded bg-slate-900 border border-slate-800 text-[10px] font-mono text-slate-300"
                    >
                      {m}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
