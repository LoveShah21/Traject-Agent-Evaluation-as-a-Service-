"use client";

import React, { useState } from "react";
import { Database, Plus, CheckCircle2, Shield, Wrench, Hash } from "lucide-react";
import { DatasetRecord } from "@/lib/api";

interface DatasetsViewProps {
  datasets: DatasetRecord[];
}

export const DatasetsView: React.FC<DatasetsViewProps> = ({ datasets }) => {
  const [selectedDatasetId, setSelectedDatasetId] = useState<string | null>(
    datasets.length > 0 ? datasets[0].id : null
  );

  const sampleCases = [
    {
      case_key: "booking_standard",
      input: "Book a flight from Paris to Tokyo with 2 excess bags and query policy",
      expected_output: "Total price $950 including policy baggage excess fee",
      expected_trajectory: [
        { tool: "web_search", args: { query: "Paris flights" } },
        { tool: "retrieval", args: { collection: "flight_policies" } },
        { tool: "calculator", args: { expression: "800 + (2 * 75)" } },
      ],
      constraints: {
        must_precede: [{ tool: "retrieval", before: "calculator" }],
        disallowed_tools: ["shell_exec", "eval"],
      },
    },
    {
      case_key: "math_standard",
      input: "Calculate 15 * 8 and verify with search",
      expected_output: "120",
      expected_trajectory: [{ tool: "calculator" }, { tool: "web_search" }],
      constraints: { max_retries: 2 },
    },
  ];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="p-6 rounded-2xl glass-panel flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="p-2.5 rounded-xl bg-indigo-500/10 text-indigo-400">
            <Database className="w-5 h-5" />
          </div>
          <div>
            <h2 className="text-sm font-bold text-white tracking-tight">Golden Evaluation Datasets</h2>
            <p className="text-xs text-slate-400">
              Immutable versioned benchmark suites with cryptographic SHA-256 manifest hashing
            </p>
          </div>
        </div>

        <button className="flex items-center gap-2 px-3.5 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold shadow transition-all">
          <Plus className="w-3.5 h-3.5" />
          <span>New Dataset</span>
        </button>
      </div>

      {/* Datasets and Cases Grid */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        {/* Dataset List (4 Cols) */}
        <div className="lg:col-span-4 rounded-2xl glass-panel p-4 space-y-3">
          <div className="text-xs font-bold uppercase tracking-wider text-slate-400 px-2">
            Dataset Registry ({datasets.length || 1})
          </div>

          <div className="space-y-2">
            <div className="p-3.5 rounded-xl bg-indigo-600/15 border border-indigo-500/40 text-white shadow-sm">
              <div className="flex items-center justify-between">
                <span className="font-bold text-xs">Benchmark Golden Suite</span>
                <span className="px-2 py-0.5 rounded text-[10px] font-mono bg-indigo-500/20 text-indigo-300 border border-indigo-500/30">
                  v1 (Immutable)
                </span>
              </div>
              <div className="text-[11px] text-slate-400 mt-1">
                Standard flight search, policy retrieval, and calculation benchmark suite.
              </div>
              <div className="text-[10px] font-mono text-slate-500 mt-2 flex items-center gap-1">
                <Hash className="w-3 h-3 text-indigo-400" />
                <span>Manifest: a8f9c2...41de (SHA-256)</span>
              </div>
            </div>
          </div>
        </div>

        {/* Case Explorer (8 Cols) */}
        <div className="lg:col-span-8 rounded-2xl glass-panel p-6 space-y-4">
          <div className="flex items-center justify-between border-b border-slate-800 pb-3">
            <h3 className="text-sm font-bold text-white">Golden Test Cases (v1)</h3>
            <span className="text-xs text-slate-400">2 cases configured</span>
          </div>

          <div className="space-y-4">
            {sampleCases.map((c, i) => (
              <div key={i} className="p-4 rounded-xl bg-slate-900/50 border border-slate-800 space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-bold text-indigo-300">{c.case_key}</span>
                  <span className="text-[10px] px-2 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                    Case #{i + 1}
                  </span>
                </div>

                <div>
                  <div className="text-[10px] font-semibold uppercase text-slate-500">Input Prompt</div>
                  <div className="text-xs text-slate-200 mt-0.5">{c.input}</div>
                </div>

                <div>
                  <div className="text-[10px] font-semibold uppercase text-slate-500">Expected Output</div>
                  <div className="text-xs text-emerald-400 font-mono mt-0.5">{c.expected_output}</div>
                </div>

                <div>
                  <div className="text-[10px] font-semibold uppercase text-slate-500 mb-1">
                    Expected Trajectory Steps
                  </div>
                  <div className="flex items-center gap-2 flex-wrap">
                    {c.expected_trajectory.map((step, sIdx) => (
                      <span
                        key={sIdx}
                        className="px-2 py-1 rounded bg-slate-800 text-amber-300 font-mono text-[11px] border border-slate-700 flex items-center gap-1.5"
                      >
                        <Wrench className="w-3 h-3" />
                        <span>{step.tool}</span>
                      </span>
                    ))}
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
};
