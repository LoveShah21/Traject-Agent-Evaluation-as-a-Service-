import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Traject — Agent Evaluation-as-a-Service",
  description: "Offline evaluation and regression detection platform for LLM agents from OpenTelemetry traces",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased min-h-screen bg-slate-950 text-slate-100">
        {children}
      </body>
    </html>
  );
}
