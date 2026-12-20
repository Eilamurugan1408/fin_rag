"use client";

import { useEffect, useRef, useState } from "react";
import { streamQuery } from "@/lib/streamQuery";
import type { ChatMessage, Chunk, Company } from "@/lib/types";
import { CitationText } from "./CitationText";
import { FiscalPeriodFilters } from "./FiscalPeriodFilters";
import { SourcesPanel } from "./SourcesPanel";

export function ChatPanel({ companies }: { companies: Company[] }) {
  const [ticker, setTicker] = useState("ALL");
  const [formType, setFormType] = useState("ALL");
  const [fiscalYear, setFiscalYear] = useState("");
  const [fiscalQuarter, setFiscalQuarter] = useState("");

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [lastChunks, setLastChunks] = useState<Chunk[]>([]);
  const [input, setInput] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [streamingText, setStreamingText] = useState("");
  const [error, setError] = useState<string | null>(null);

  const scrollRef = useRef<HTMLDivElement>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
  }, [messages, streamingText]);

  async function handleSubmit() {
    const query = input.trim();
    if (!query || streaming) return;

    setInput("");
    setError(null);
    setMessages((prev) => [...prev, { role: "user", content: query }]);
    setStreaming(true);
    setStreamingText("");
    setLastChunks([]);

    const controller = new AbortController();
    abortRef.current = controller;
    let finalChunks: Chunk[] = [];
    let finalText = "";

    await streamQuery(
      {
        query,
        ticker: ticker === "ALL" ? null : ticker,
        form_type: formType === "ALL" ? null : formType,
        fiscal_year: fiscalYear ? Number(fiscalYear) : null,
        fiscal_quarter: fiscalQuarter ? Number(fiscalQuarter) : null,
      },
      {
        onSources: (chunks) => {
          finalChunks = chunks;
          setLastChunks(chunks);
        },
        onToken: (text) => {
          finalText += text;
          setStreamingText((prev) => prev + text);
        },
        onError: (detail) => setError(detail),
        onDone: () => {},
      },
      controller.signal
    );

    if (controller.signal.aborted) return;
    setStreaming(false);
    setStreamingText("");
    if (finalText) {
      setMessages((prev) => [...prev, { role: "assistant", content: finalText, chunks: finalChunks }]);
    }
  }

  function clearChat() {
    abortRef.current?.abort();
    setMessages([]);
    setLastChunks([]);
    setStreaming(false);
    setStreamingText("");
    setError(null);
  }

  return (
    <div className="flex flex-col lg:flex-row gap-6">
      <div className="flex-1 min-w-0 flex flex-col">
        <h3 className="text-lg font-semibold mb-3">💬 RAG Chat Room</h3>

        <div className="glass-card p-4 mb-4 grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3 items-end">
          <select className="bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm" value={ticker} onChange={(e) => setTicker(e.target.value)}>
            <option value="ALL">ALL</option>
            {companies.map((c) => (
              <option key={c.ticker} value={c.ticker}>{c.ticker}</option>
            ))}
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

        <button onClick={clearChat} className="self-start mb-3 text-xs text-[var(--muted)] hover:text-white border border-[var(--border)] rounded-md px-3 py-1.5">
          🧹 Clear Chat History
        </button>

        <div ref={scrollRef} className="flex-1 min-h-[320px] max-h-[520px] overflow-y-auto scrollbar-thin space-y-4 pr-1">
          {messages.map((msg, i) => (
            <div key={i} className={`flex ${msg.role === "user" ? "justify-end" : "justify-start"}`}>
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-2.5 text-sm ${
                  msg.role === "user"
                    ? "bg-indigo-600 text-white"
                    : "glass-card"
                }`}
              >
                {msg.role === "user" ? (
                  <>
                    <strong>You:</strong> {msg.content}
                  </>
                ) : (
                  <CitationText text={msg.content} chunks={msg.chunks} />
                )}
              </div>
            </div>
          ))}
          {streaming && (
            <div className="flex justify-start">
              <div className="max-w-[85%] rounded-2xl px-4 py-2.5 text-sm glass-card">
                <CitationText text={streamingText || "Thinking"} chunks={lastChunks} />
                <span className="cursor-blink">▌</span>
              </div>
            </div>
          )}
        </div>

        {error && <p className="text-sm text-red-400 mt-2">{error}</p>}

        <div className="mt-4 flex gap-2">
          <input
            className="flex-1 bg-white/5 border border-[var(--border)] rounded-full px-4 py-2.5 text-sm focus:outline-none focus:border-[var(--accent-a)]"
            placeholder="Ask a financial question, e.g., 'What were the primary risk factors?'"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && handleSubmit()}
            disabled={streaming}
          />
          <button
            onClick={handleSubmit}
            disabled={streaming || !input.trim()}
            className="bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white px-5 py-2.5 rounded-full text-sm font-medium"
          >
            Send
          </button>
        </div>
      </div>

      <div className="w-full lg:w-96 shrink-0">
        <h3 className="text-lg font-semibold mb-3">🔍 Retrieved Sources</h3>
        <SourcesPanel chunks={lastChunks} emptyHint="Sources panel is empty. Submit a query in the Chat Room to retrieve relevant source chunks." />
      </div>
    </div>
  );
}
