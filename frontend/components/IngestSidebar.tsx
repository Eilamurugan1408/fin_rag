"use client";

import { useEffect, useState } from "react";
import { getDocuments, triggerSecIngest, triggerTranscriptIngest } from "@/lib/api";
import type { Company, DocumentRecord } from "@/lib/types";
import { StatusBadge } from "./StatusBadge";
import { IngestionJobs } from "./IngestionJobs";

const CURRENT_YEAR = new Date().getFullYear();

export function IngestSidebar({
  companies,
  onIngested,
}: {
  companies: Company[];
  onIngested: () => void;
}) {
  const [activeTab, setActiveTab] = useState<"edgar" | "transcript">("edgar");
  const [jobsRevision, setJobsRevision] = useState(0);

  // EDGAR ingest form state
  const [secTicker, setSecTicker] = useState("AAPL");
  const [secForm, setSecForm] = useState("10-K");
  const [secYear, setSecYear] = useState(CURRENT_YEAR);
  const [secQuarter, setSecQuarter] = useState("");
  const [secBusy, setSecBusy] = useState(false);
  const [secMessage, setSecMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);

  // Transcript ingest form state
  const [trTicker, setTrTicker] = useState("TSLA");
  const [trYear, setTrYear] = useState(CURRENT_YEAR);
  const [trQuarter, setTrQuarter] = useState<number | null>(null);
  const [trFile, setTrFile] = useState<File | null>(null);
  const [trBusy, setTrBusy] = useState(false);
  const [trMessage, setTrMessage] = useState<{ type: "success" | "error"; text: string } | null>(null);

  // Corpora audit list
  const [auditTicker, setAuditTicker] = useState("All");
  const [documents, setDocuments] = useState<DocumentRecord[]>([]);

  useEffect(() => {
    getDocuments(auditTicker === "All" ? null : auditTicker).then(setDocuments);
  }, [auditTicker, companies]);

  async function handleSecIngest() {
    if (!secTicker.trim()) {
      setSecMessage({ type: "error", text: "Please enter a ticker symbol." });
      return;
    }
    setSecBusy(true);
    setSecMessage(null);
    const quarter = secForm === "10-Q" && secQuarter ? Number(secQuarter) : undefined;
    const { ok, detail } = await triggerSecIngest(secTicker.toUpperCase().trim(), secForm, secYear, quarter);
    setSecBusy(false);
    if (ok) {
      setSecMessage({ type: "success", text: detail });
      setJobsRevision((value) => value + 1);
    } else {
      setSecMessage({ type: "error", text: `Failed to start ingestion: ${detail}` });
    }
  }

  async function handleTranscriptIngest() {
    if (!trTicker.trim()) {
      setTrMessage({ type: "error", text: "Please enter a ticker symbol." });
      return;
    }
    if (!trFile) {
      setTrMessage({ type: "error", text: "Please select a file to upload." });
      return;
    }
    setTrBusy(true);
    setTrMessage(null);
    const { ok, detail } = await triggerTranscriptIngest(trTicker.toUpperCase().trim(), trYear, trQuarter, trFile);
    setTrBusy(false);
    if (ok) {
      setTrMessage({ type: "success", text: detail });
      setJobsRevision((value) => value + 1);
    } else {
      setTrMessage({ type: "error", text: `Ingestion failed: ${detail}` });
    }
  }

  return (
    <aside className="w-full lg:w-80 shrink-0 bg-[var(--surface)] border-r border-[var(--border)] p-5 space-y-6 overflow-y-auto scrollbar-thin">
      <div>
        <h2 className="text-[var(--accent-a)] text-lg font-semibold border-b border-[var(--border)] pb-2 mb-4">
          📥 Ingest Documents
        </h2>

        <div className="flex gap-1 mb-4 text-sm">
          <button
            className={`flex-1 py-1.5 rounded-md ${activeTab === "edgar" ? "bg-indigo-600 text-white" : "bg-white/5 text-[var(--muted)]"}`}
            onClick={() => setActiveTab("edgar")}
          >
            EDGAR (SEC)
          </button>
          <button
            className={`flex-1 py-1.5 rounded-md ${activeTab === "transcript" ? "bg-indigo-600 text-white" : "bg-white/5 text-[var(--muted)]"}`}
            onClick={() => setActiveTab("transcript")}
          >
            Transcript Upload
          </button>
        </div>

        {activeTab === "edgar" ? (
          <div className="space-y-3">
            <p className="text-xs text-[var(--muted)]">Pull 10-K/10-Q filings directly from SEC EDGAR</p>
            <input
              className="w-full bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm"
              value={secTicker}
              onChange={(e) => setSecTicker(e.target.value.toUpperCase())}
              placeholder="Ticker Symbol"
            />
            <select
              className="w-full bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm"
              value={secForm}
              onChange={(e) => setSecForm(e.target.value)}
            >
              <option value="10-K">10-K</option>
              <option value="10-Q">10-Q</option>
            </select>
            <input
              type="number"
              aria-label="Filing fiscal year"
              min={1900}
              max={9998}
              className="w-full bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm"
              value={secYear}
              onChange={(e) => setSecYear(Number(e.target.value))}
            />
            {secForm === "10-Q" && (
              <select
                aria-label="Filing fiscal quarter"
                className="w-full bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm"
                value={secQuarter}
                onChange={(event) => setSecQuarter(event.target.value)}
              >
                <option value="">All fiscal quarters</option>
                <option value="1">Q1</option>
                <option value="2">Q2</option>
                <option value="3">Q3</option>
              </select>
            )}
            <button
              disabled={secBusy}
              onClick={handleSecIngest}
              className="w-full bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-sm font-medium py-2 rounded-md transition-colors"
            >
              {secBusy ? "Starting…" : "Download & Index SEC Filings"}
            </button>
            {secMessage && (
              <p className={`text-xs ${secMessage.type === "success" ? "text-emerald-400" : "text-red-400"}`}>
                {secMessage.text}
              </p>
            )}
          </div>
        ) : (
          <div className="space-y-3">
            <p className="text-xs text-[var(--muted)]">Upload earnings transcript (PDF/TXT)</p>
            <input
              className="w-full bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm"
              value={trTicker}
              onChange={(e) => setTrTicker(e.target.value.toUpperCase())}
              placeholder="Ticker Symbol"
            />
            <input
              type="number"
              aria-label="Transcript fiscal year"
              min={1900}
              max={9998}
              className="w-full bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm"
              value={trYear}
              onChange={(e) => setTrYear(Number(e.target.value))}
            />
            <select
              className="w-full bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm"
              value={trQuarter ?? ""}
              onChange={(e) => setTrQuarter(e.target.value ? Number(e.target.value) : null)}
            >
              <option value="">N/A</option>
              <option value="1">Q1</option>
              <option value="2">Q2</option>
              <option value="3">Q3</option>
              <option value="4">Q4</option>
            </select>
            <input
              type="file"
              accept=".pdf,.txt"
              className="w-full text-xs text-[var(--muted)] file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:bg-indigo-600 file:text-white file:text-xs"
              onChange={(e) => setTrFile(e.target.files?.[0] ?? null)}
            />
            <button
              disabled={trBusy}
              onClick={handleTranscriptIngest}
              className="w-full bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white text-sm font-medium py-2 rounded-md transition-colors"
            >
              {trBusy ? "Uploading…" : "Upload and Ingest Transcript"}
            </button>
            {trMessage && (
              <p className={`text-xs ${trMessage.type === "success" ? "text-emerald-400" : "text-red-400"}`}>
                {trMessage.text}
              </p>
            )}
          </div>
        )}
      </div>

      <IngestionJobs refreshKey={jobsRevision} onCompleted={onIngested} />

      <div>
        <h2 className="text-[var(--accent-a)] text-lg font-semibold border-b border-[var(--border)] pb-2 mb-4">
          📋 Ingested Corpora
        </h2>
        {companies.length === 0 ? (
          <p className="text-xs text-amber-400 bg-amber-400/10 rounded-md p-2">
            No companies registered in database yet.
          </p>
        ) : (
          <>
            <select
              className="w-full bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm mb-3"
              value={auditTicker}
              onChange={(e) => setAuditTicker(e.target.value)}
            >
              <option value="All">All</option>
              {companies.map((c) => (
                <option key={c.ticker} value={c.ticker}>
                  {c.ticker}
                </option>
              ))}
            </select>
            {documents.length === 0 ? (
              <p className="text-xs text-[var(--muted)] bg-white/5 rounded-md p-2">No documents found for selection.</p>
            ) : (
              <div className="space-y-2">
                {documents.slice(0, 12).map((d) => (
                  <div key={d.id} className="glass-card p-3 text-xs">
                    <strong>
                      {d.ticker} — {d.form_type}
                    </strong>
                    <br />
                    {d.fiscal_year && (
                      <>
                        FY{d.fiscal_year}{d.fiscal_quarter ? ` Q${d.fiscal_quarter}` : ""}
                        {d.report_date ? ` · Period ended ${d.report_date}` : ""}
                        <br />
                      </>
                    )}
                    {d.form_type === "TRANSCRIPT" ? "Uploaded" : "Filed"} {d.filing_date}
                    <br />
                    Status: <StatusBadge status={d.status} />
                  </div>
                ))}
                {documents.length > 12 && (
                  <p className="text-xs text-[var(--muted)]">And {documents.length - 12} more documents...</p>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </aside>
  );
}
