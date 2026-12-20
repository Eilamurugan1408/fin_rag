"use client";

import { useState } from "react";
import { formatSourceLabel } from "@/lib/sourceLabel";
import type { Chunk } from "@/lib/types";

function SourceItem({ chunk, index, defaultOpen }: { chunk: Chunk; index: number; defaultOpen: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const meta = chunk.metadata;
  const relLabel = chunk.distance > 0 ? `Distance: ${chunk.distance.toFixed(4)}` : "BM25 Match";

  return (
    <div className="glass-card p-3">
      <button
        className="w-full flex items-center justify-between text-left text-sm font-medium"
        onClick={() => setOpen((o) => !o)}
      >
        <span>
          [{index + 1}] {formatSourceLabel(meta)}
          {meta.page ? ` — Page ${meta.page}` : ""}
        </span>
        <span className="text-[var(--muted)] text-xs ml-2">{open ? "▲" : "▼"}</span>
      </button>
      {open && (
        <div className="mt-2">
          <div className="flex justify-between text-xs text-[var(--muted)] mb-2">
            <span>
              <strong className="text-[var(--foreground)]">Source Type:</strong> {meta.form_type}
            </span>
            <span>
              <strong className="text-[var(--foreground)]">Relevance:</strong> {relLabel}
            </span>
          </div>
          <p className="text-sm whitespace-pre-wrap text-[var(--foreground)]/90">{chunk.text}</p>
          {meta.doc_id && <p className="text-xs text-[var(--muted)] mt-2">Chunk ID: {chunk.id}</p>}
        </div>
      )}
    </div>
  );
}

export function SourcesPanel({ chunks, emptyHint }: { chunks: Chunk[]; emptyHint: string }) {
  if (!chunks.length) {
    return (
      <div className="glass-card p-4 text-sm text-[var(--muted)]">{emptyHint}</div>
    );
  }
  return (
    <div className="space-y-2">
      <p className="text-xs text-[var(--muted)]">
        Retrieved {chunks.length} source chunks, reranked for this query:
      </p>
      {chunks.map((chunk, idx) => (
        <SourceItem key={chunk.id} chunk={chunk} index={idx} defaultOpen={idx === 0} />
      ))}
    </div>
  );
}
