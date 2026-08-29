export default function Home() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center p-12 text-center">
      <div className="max-w-3xl space-y-6">
        <div className="inline-flex items-center space-x-2 rounded-full border border-indigo-500/30 bg-indigo-500/10 px-4 py-1.5 text-xs font-semibold text-indigo-400">
          <span>v0.1.0 • Modular Monolith</span>
        </div>
        <h1 className="text-4xl font-extrabold tracking-tight sm:text-6xl text-white">
          Traject
        </h1>
        <p className="text-xl text-slate-400">
          Agent Evaluation-as-a-Service Platform. Continuous offline evaluation and SPC regression detection from OpenTelemetry traces.
        </p>
        <div className="flex justify-center gap-4 pt-4">
          <a
            href="http://localhost:8000/docs"
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-lg bg-indigo-600 px-5 py-3 text-sm font-medium text-white hover:bg-indigo-500 transition"
          >
            API Documentation
          </a>
          <a
            href="http://localhost:8000/health"
            target="_blank"
            rel="noopener noreferrer"
            className="rounded-lg border border-slate-700 bg-slate-900 px-5 py-3 text-sm font-medium text-slate-300 hover:bg-slate-800 transition"
          >
            Health Probe
          </a>
        </div>
      </div>
    </main>
  );
}
