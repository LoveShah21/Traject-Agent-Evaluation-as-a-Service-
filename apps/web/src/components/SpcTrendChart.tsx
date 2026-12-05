"use client";

import React from "react";
import { ScoreHistoryResponse } from "@/lib/api";

interface SpcTrendChartProps {
  history: ScoreHistoryResponse | null;
}

export const SpcTrendChart: React.FC<SpcTrendChartProps> = ({ history }) => {
  const points = history?.points || [];
  const spc = history?.spc;

  if (points.length === 0) {
    return (
      <div className="h-48 w-full bg-slate-950/60 rounded-xl border border-slate-800/80 flex items-center justify-center text-xs text-slate-500">
        No completed evaluation runs yet. Trigger an evaluation run to plot the SPC control chart.
      </div>
    );
  }

  const width = 760;
  const height = 180;
  const padLeft = 44;
  const padRight = 24;
  const padTop = 18;
  const padBottom = 28;
  const innerW = width - padLeft - padRight;
  const innerH = height - padTop - padBottom;

  const yFor = (score: number) => {
    const clamped = Math.max(0, Math.min(1, score));
    return padTop + (1 - clamped) * innerH;
  };

  const xFor = (idx: number) => {
    if (points.length === 1) return padLeft + innerW / 2;
    return padLeft + (idx / (points.length - 1)) * innerW;
  };

  const linePath = points
    .map((pt, i) => `${i === 0 ? "M" : "L"} ${xFor(i).toFixed(1)} ${yFor(pt.overall_score).toFixed(1)}`)
    .join(" ");

  const ucl = spc?.ucl ?? 1.0;
  const lcl = spc?.lcl ?? 0.0;
  const mean = spc?.mean ?? 0.0;

  return (
    <div className="w-full bg-slate-950/60 rounded-xl border border-slate-800/80 p-3">
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full h-44 overflow-visible">
        {/* Y-axis grid ticks */}
        {[0, 0.25, 0.5, 0.75, 1.0].map((tick) => {
          const y = yFor(tick);
          return (
            <g key={tick}>
              <line x1={padLeft} y1={y} x2={width - padRight} y2={y} stroke="#1e293b" strokeWidth="1" />
              <text x={padLeft - 6} y={y + 3} textAnchor="end" className="fill-slate-500 text-[9px] font-mono">
                {tick.toFixed(2)}
              </text>
            </g>
          );
        })}

        {/* UCL, Mean, LCL reference lines */}
        <line
          x1={padLeft}
          y1={yFor(ucl)}
          x2={width - padRight}
          y2={yFor(ucl)}
          stroke="#10b981"
          strokeDasharray="4 4"
          strokeWidth="1"
          opacity="0.7"
        />
        <line
          x1={padLeft}
          y1={yFor(mean)}
          x2={width - padRight}
          y2={yFor(mean)}
          stroke="#6366f1"
          strokeWidth="1.2"
          opacity="0.7"
        />
        <line
          x1={padLeft}
          y1={yFor(lcl)}
          x2={width - padRight}
          y2={yFor(lcl)}
          stroke="#f43f5e"
          strokeDasharray="4 4"
          strokeWidth="1.2"
          opacity="0.8"
        />

        {/* Score trend polyline */}
        {points.length > 1 && (
          <path d={linePath} fill="none" stroke="#818cf8" strokeWidth="2" />
        )}

        {/* Run points & regression markers */}
        {points.map((pt, i) => {
          const cx = xFor(i);
          const cy = yFor(pt.overall_score);
          return (
            <g key={pt.run_id}>
              <circle
                cx={cx}
                cy={cy}
                r={pt.is_regression ? 6 : 4}
                fill={pt.is_regression ? "#f43f5e" : "#6366f1"}
                stroke={pt.is_regression ? "#ffffff" : "#0f172a"}
                strokeWidth="2"
              >
                <title>
                  {`${pt.name || pt.run_id.slice(0, 8)}: ${(pt.overall_score * 100).toFixed(1)}%${pt.is_regression ? " (REGRESSION)" : ""}`}
                </title>
              </circle>
              <text
                x={cx}
                y={height - 6}
                textAnchor="middle"
                className="fill-slate-400 text-[9px] font-mono"
              >
                {(pt.name || `Run ${i + 1}`).slice(0, 10)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
};

