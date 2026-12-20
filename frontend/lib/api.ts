import type { Company, DocumentRecord, IngestionJob } from "./types";
import type {
  CalculationRequest, CalculationResult, FinancialComparisonRequest, FinancialComparisonResult,
} from "./financials";

export const BACKEND_URL =
  process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";

export async function checkHealth(): Promise<boolean> {
  try {
    const res = await fetch(`${BACKEND_URL}/health`, {
      signal: AbortSignal.timeout(3000),
      cache: "no-store",
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function getCompanies(): Promise<Company[]> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/v1/companies`, {
      cache: "no-store",
    });
    if (!res.ok) return [];
    const data = await res.json();
    return data.companies ?? [];
  } catch {
    return [];
  }
}

export async function getDocuments(ticker?: string | null): Promise<DocumentRecord[]> {
  try {
    const url = new URL(`${BACKEND_URL}/api/v1/documents`);
    if (ticker) url.searchParams.set("ticker", ticker);
    const res = await fetch(url.toString(), { cache: "no-store" });
    if (!res.ok) return [];
    const data = await res.json();
    return data.documents ?? [];
  } catch {
    return [];
  }
}

export async function triggerSecIngest(
  ticker: string,
  formType: string,
  fiscalYear: number,
  fiscalQuarter?: number
): Promise<{ ok: boolean; detail: string }> {
  try {
    const res = await fetch(`${BACKEND_URL}/api/v1/ingest`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ ticker, form_type: formType, fiscal_year: fiscalYear, fiscal_quarter: fiscalQuarter }),
    });
    const data = await res.json();
    return { ok: res.ok, detail: data.message ?? data.detail ?? "" };
  } catch (e) {
    return { ok: false, detail: `Failed to reach backend: ${e}` };
  }
}

export async function triggerTranscriptIngest(
  ticker: string,
  year: number,
  quarter: number | null,
  file: File
): Promise<{ ok: boolean; detail: string }> {
  try {
    const formData = new FormData();
    formData.set("ticker", ticker);
    formData.set("year", String(year));
    if (quarter) formData.set("quarter", String(quarter));
    formData.set("file", file);

    const res = await fetch(`${BACKEND_URL}/api/v1/ingest/transcript`, {
      method: "POST",
      body: formData,
    });
    const data = await res.json();
    return { ok: res.ok, detail: data.message ?? data.detail ?? "" };
  } catch (e) {
    return { ok: false, detail: `Failed to reach backend: ${e}` };
  }
}

export async function getIngestionJobs(): Promise<IngestionJob[]> {
  const response = await fetch(`${BACKEND_URL}/api/v1/ingest/jobs?limit=8`, { cache: "no-store" });
  if (!response.ok) throw new Error("Could not load ingestion jobs.");
  return (await response.json()).jobs;
}

export async function retryIngestionJob(id: string): Promise<void> {
  const response = await fetch(`${BACKEND_URL}/api/v1/ingest/jobs/${encodeURIComponent(id)}/retry`, { method: "POST" });
  if (!response.ok) throw new Error("Could not retry the ingestion job.");
}

async function requestFinancials<Result>(path: string, payload: CalculationRequest | FinancialComparisonRequest): Promise<Result> {
  const response = await fetch(`${BACKEND_URL}/api/v1/financials/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : "Check the ticker and fiscal period.");
  }
  return data;
}

export function calculateFinancials(payload: CalculationRequest): Promise<CalculationResult> {
  return requestFinancials("calculate", payload);
}

export function compareFinancials(payload: FinancialComparisonRequest): Promise<FinancialComparisonResult> {
  return requestFinancials("compare", payload);
}
