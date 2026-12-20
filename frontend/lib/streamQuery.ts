import { BACKEND_URL } from "./api";
import type { Chunk } from "./types";

export type QueryPayload = {
  query: string;
  ticker?: string | null;
  form_type?: string | null;
  year?: number | null;
  fiscal_year?: number | null;
  fiscal_quarter?: number | null;
  n_results?: number;
};

export type StreamCallbacks = {
  onSources?: (chunks: Chunk[]) => void;
  onToken?: (text: string) => void;
  onError?: (detail: string) => void;
  onDone?: () => void;
};

/**
 * Consumes the backend's SSE endpoint (POST /api/v1/query/stream). Uses fetch + a
 * ReadableStream reader rather than EventSource, since EventSource can't send a POST body.
 */
export async function streamQuery(
  payload: QueryPayload,
  callbacks: StreamCallbacks,
  signal?: AbortSignal
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${BACKEND_URL}/api/v1/query/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ n_results: 8, ...payload }),
      signal,
    });
  } catch (e) {
    if ((e as Error)?.name === "AbortError") return;
    callbacks.onError?.(`Failed to connect to backend: ${e}`);
    return;
  }

  if (!res.ok || !res.body) {
    const text = await res.text().catch(() => "");
    callbacks.onError?.(`API Error (${res.status}): ${text}`);
    return;
  }

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let eventType = "";

  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? ""; // last (possibly incomplete) line stays buffered

      for (const rawLine of lines) {
        const line = rawLine.replace(/\r$/, "");
        if (!line) continue;

        if (line.startsWith("event:")) {
          eventType = line.slice("event:".length).trim();
        } else if (line.startsWith("data:")) {
          const dataStr = line.slice("data:".length).trim();
          if (!dataStr) continue;
          let data: any;
          try {
            data = JSON.parse(dataStr);
          } catch {
            continue;
          }
          if (eventType === "sources") {
            callbacks.onSources?.(data.chunks ?? []);
          } else if (eventType === "token") {
            if (data.text) callbacks.onToken?.(data.text);
          } else if (eventType === "error") {
            callbacks.onError?.(data.detail ?? "Unknown error");
          } else if (eventType === "done") {
            callbacks.onDone?.();
          }
        }
      }
    }
  } catch (e) {
    if ((e as Error)?.name !== "AbortError") {
      callbacks.onError?.(`Stream interrupted: ${e}`);
    }
  }
}
