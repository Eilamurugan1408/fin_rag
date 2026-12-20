import { BACKEND_URL } from "@/lib/api";
import { formatSourceLabel } from "@/lib/sourceLabel";
import type { Chunk } from "@/lib/types";

const CITATION_PATTERN = /(\[Source:[^\]]+\])/g;
const NUMBERED_CITATION = /^\[Source: ([1-9]\d*)\]$/;

export function CitationText({ text, chunks }: { text: string; chunks: Chunk[] }) {
  const parts = text.split(CITATION_PATTERN);
  return (
    <span className="whitespace-pre-wrap">
      {parts.map((part, i) => {
        const citation = NUMBERED_CITATION.exec(part);
        if (!citation) return <span key={i}>{part}</span>;

        const chunk = chunks[Number(citation[1]) - 1];
        if (!chunk?.source_url) return <span key={i}>[Source unavailable]</span>;

        const meta = chunk.metadata;
        const page = meta.page ? `, p. ${meta.page}` : "";
        return (
          <a
            key={i}
            className="citation underline"
            href={`${BACKEND_URL.replace(/\/$/, "")}${chunk.source_url}`}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={`Source ${citation[1]}: ${formatSourceLabel(meta)}${page} (opens in a new tab)`}
          >
            {part}
          </a>
        );
      })}
    </span>
  );
}
