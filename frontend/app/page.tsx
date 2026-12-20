"use client";

import { useCallback, useEffect, useState } from "react";
import { checkHealth, getCompanies } from "@/lib/api";
import type { Company } from "@/lib/types";
import { Header } from "@/components/Header";
import { IngestSidebar } from "@/components/IngestSidebar";
import { ChatPanel } from "@/components/ChatPanel";
import { ComparativePanel } from "@/components/ComparativePanel";
import { FinancialsPanel } from "@/components/FinancialsPanel";

export default function Home() {
  const [backendOnline, setBackendOnline] = useState<boolean | null>(null);
  const [companies, setCompanies] = useState<Company[]>([]);
  const [activeTab, setActiveTab] = useState<"chat" | "comparative" | "financials">("chat");

  const refresh = useCallback(async () => {
    const [online, comps] = await Promise.all([checkHealth(), getCompanies()]);
    setBackendOnline(online);
    setCompanies(comps);
  }, []);

  useEffect(() => {
    refresh();
    const interval = setInterval(refresh, 15000);
    return () => clearInterval(interval);
  }, [refresh]);

  if (backendOnline === false) {
    return (
      <div className="flex-1 flex items-center justify-center p-8">
        <div className="max-w-lg glass-card p-6">
          <p className="text-red-400 font-semibold mb-2">🚨 Error: Backend API Server is Offline</p>
          <p className="text-sm text-[var(--muted)]">
            FinSight AI relies on its FastAPI backend to parse documents, compute embeddings, and search
            ChromaDB. Please start the server with:
          </p>
          <pre className="mt-3 bg-black/40 rounded-md p-3 text-xs overflow-x-auto">
            .venv\Scripts\uvicorn.exe finsight.api.main:app --reload
          </pre>
        </div>
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col lg:flex-row">
      <IngestSidebar companies={companies} onIngested={refresh} />

      <main className="flex-1 min-w-0 p-6 overflow-y-auto scrollbar-thin">
        <Header />

        <div className="flex flex-wrap gap-1 mb-6 max-w-xl text-sm">
          <button
            className={`flex-1 py-2 rounded-md ${activeTab === "chat" ? "bg-indigo-600 text-white" : "bg-white/5 text-[var(--muted)]"}`}
            onClick={() => setActiveTab("chat")}
          >
            💬 Single-Company Chat
          </button>
          <button
            className={`flex-1 py-2 rounded-md ${activeTab === "comparative" ? "bg-indigo-600 text-white" : "bg-white/5 text-[var(--muted)]"}`}
            onClick={() => setActiveTab("comparative")}
          >
            ⚖️ Comparative Analysis
          </button>
          <button
            className={`flex-1 py-2 rounded-md ${activeTab === "financials" ? "bg-indigo-600 text-white" : "bg-white/5 text-[var(--muted)]"}`}
            onClick={() => setActiveTab("financials")}
          >
            Financial calculations
          </button>
        </div>

        {activeTab === "chat" && <ChatPanel companies={companies} />}
        {activeTab === "comparative" && <ComparativePanel companies={companies} />}
        {activeTab === "financials" && <FinancialsPanel companies={companies} />}
      </main>
    </div>
  );
}
