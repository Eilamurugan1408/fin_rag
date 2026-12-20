"use client";

import { useState } from "react";
import { streamQuery } from "@/lib/streamQuery";
import type { Chunk, Company } from "@/lib/types";
import { CitationText } from "./CitationText";
import { FinancialsPanel } from "./FinancialsPanel";
import { FiscalPeriodFilters } from "./FiscalPeriodFilters";
import { SourcesPanel } from "./SourcesPanel";

type SideState = {
  text: string;
  chunks: Chunk[];
  error: string | null;
};

const EMPTY_SIDE: SideState = { text: "", chunks: [], error: null };

function ResultColumn({ ticker, state }: { ticker: string; state: SideState }) {
  return (
    <div>
      <h4 className="font-semibold mb-2">{ticker}</h4>
      {state.error ? (
        <p className="text-sm text-red-400">{state.error}</p>
      ) : (
        <div className="glass-card p-4 text-sm min-h-[80px]">
          <CitationText text={state.text || "_No answer generated._"} chunks={state.chunks} />
        </div>
      )}
      <div className="mt-3">
        <SourcesPanel chunks={state.chunks} emptyHint="No source chunks retrieved." />
      </div>
    </div>
  );
}

export function ComparativePanel({ companies }: { companies: Company[] }) {
  const [mode, setMode] = useState<"financials" | "documents">("financials");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-2" role="group" aria-label="Comparison mode">
        <button
          type="button"
          aria-pressed={mode === "financials"}
          className={`rounded-md px-3 py-2 text-sm ${mode === "financials" ? "bg-indigo-600 text-white" : "bg-white/5"}`}
          onClick={() => setMode("financials")}
        >
          SEC figures
        </button>
        <button
          type="button"
          aria-pressed={mode === "documents"}
          className={`rounded-md px-3 py-2 text-sm ${mode === "documents" ? "bg-indigo-600 text-white" : "bg-white/5"}`}
          onClick={() => setMode("documents")}
        >
          Document answers
        </button>
      </div>
      {mode === "financials" ? <FinancialsPanel companies={companies} compare /> : <DocumentComparison companies={companies} />}
    </div>
  );
}

function DocumentComparison({ companies }: { companies: Company[] }) {
  const tickers = companies.map((c) => c.ticker);

  const [tickerA, setTickerA] = useState(tickers[0] ?? "");
  const [tickerB, setTickerB] = useState(tickers[1] ?? tickers[0] ?? "");
  const [formType, setFormType] = useState("ALL");
  const [fiscalYear, setFiscalYear] = useState("");
  const [fiscalQuarter, setFiscalQuarter] = useState("");
  const [question, setQuestion] = useState("");
  const [busy, setBusy] = useState(false);
  const [hasResult, setHasResult] = useState(false);
  const [resultQuery, setResultQuery] = useState("");
  const [stateA, setStateA] = useState<SideState>(EMPTY_SIDE);
  const [stateB, setStateB] = useState<SideState>(EMPTY_SIDE);

  if (tickers.length < 2) {
    return (
      <div className="glass-card p-4 text-sm text-[var(--muted)]">
        Ingest documents for at least two companies (via the sidebar) to use comparative mode.
      </div>
    );
  }

  const sameTicker = tickerA === tickerB;

  async function handleCompare() {
    if (!question.trim() || sameTicker) return;
    setBusy(true);
    setHasResult(false);
    setStateA({ ...EMPTY_SIDE });
    setStateB({ ...EMPTY_SIDE });

    const payloadBase = {
      query: question,
      form_type: formType === "ALL" ? null : formType,
      fiscal_year: fiscalYear ? Number(fiscalYear) : null,
      fiscal_quarter: fiscalQuarter ? Number(fiscalQuarter) : null,
    };

    await Promise.all([
      streamQuery(
        { ...payloadBase, ticker: tickerA },
        {
          onSources: (chunks) => setStateA((s) => ({ ...s, chunks })),
          onToken: (text) => setStateA((s) => ({ ...s, text: s.text + text })),
          onError: (detail) => setStateA((s) => ({ ...s, error: detail })),
        }
      ),
      streamQuery(
        { ...payloadBase, ticker: tickerB },
        {
          onSources: (chunks) => setStateB((s) => ({ ...s, chunks })),
          onToken: (text) => setStateB((s) => ({ ...s, text: s.text + text })),
          onError: (detail) => setStateB((s) => ({ ...s, error: detail })),
        }
      ),
    ]);

    setResultQuery(question);
    setHasResult(true);
    setBusy(false);
  }

  return (
    <div>
      <h3 className="text-lg font-semibold mb-1">⚖️ Comparative Analysis</h3>
      <p className="text-sm text-[var(--muted)] mb-4">
        Ask one question, answered independently and grounded for two companies side-by-side.
      </p>

      <div className="glass-card p-4 grid grid-cols-1 sm:grid-cols-3 xl:grid-cols-5 gap-3 mb-3 items-end">
        <select className="bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm" value={tickerA} onChange={(e) => setTickerA(e.target.value)}>
          {tickers.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <select className="bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm" value={tickerB} onChange={(e) => setTickerB(e.target.value)}>
          {tickers.map((t) => <option key={t} value={t}>{t}</option>)}
        </select>
        <select className="bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm" value={formType} onChange={(e) => setFormType(e.target.value)}>
          <option value="ALL">ALL</option>
          <option value="10-K">10-K</option>
          <option value="10-Q">10-Q</option>
          <option value="TRANSCRIPT">TRANSCRIPT</option>
        </select>
        <FiscalPeriodFilters
          year={fiscalYear}
          quarter={fiscalQuarter}
          onYearChange={setFiscalYear}
          onQuarterChange={setFiscalQuarter}
        />
      </div>

      {sameTicker && (
        <p className="text-sm text-amber-400 bg-amber-400/10 rounded-md p-2 mb-3">
          Choose two different companies to compare.
        </p>
      )}

      <div className="flex gap-2 mb-4">
        <input
          className="flex-1 bg-white/5 border border-[var(--border)] rounded-full px-4 py-2.5 text-sm focus:outline-none focus:border-[var(--accent-a)]"
          placeholder="e.g. What did management say about revenue growth guidance?"
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && handleCompare()}
        />
        <button
          onClick={handleCompare}
          disabled={busy || sameTicker || !question.trim()}
          className="bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white px-5 py-2.5 rounded-full text-sm font-medium whitespace-nowrap"
        >
          {busy ? "Comparing…" : "⚖️ Compare"}
        </button>
      </div>

      {(busy || hasResult) && (
        <div>
          <hr className="border-[var(--border)] mb-4" />
          <p className="text-sm mb-4">
            <strong>Q:</strong> {busy ? question : resultQuery}
          </p>
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <ResultColumn ticker={tickerA} state={stateA} />
            <ResultColumn ticker={tickerB} state={stateB} />
          </div>
          {hasResult && !busy && (
            <button
              onClick={() => {
                setHasResult(false);
                setStateA(EMPTY_SIDE);
                setStateB(EMPTY_SIDE);
              }}
              className="mt-4 text-xs text-[var(--muted)] hover:text-white border border-[var(--border)] rounded-md px-3 py-1.5"
            >
              🧹 Clear Comparison
            </button>
          )}
        </div>
      )}
    </div>
  );
}
