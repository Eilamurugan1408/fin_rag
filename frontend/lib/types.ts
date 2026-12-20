export type Company = {
  ticker: string;
  name: string;
  cik: string;
};

export type DocumentStatus = "PENDING" | "PROCESSED" | "FAILED";

export type IngestionJob = {
  id: string;
  ticker: string;
  form_type: string;
  fiscal_year: number;
  fiscal_quarter: number | null;
  status: "queued" | "running" | "succeeded" | "failed";
  attempts: number;
  last_error: string | null;
  document_ids: string[];
};

export type DocumentRecord = {
  id: string;
  ticker: string;
  form_type: string;
  filing_date: string;
  report_date?: string | null;
  fiscal_year?: number | null;
  fiscal_quarter?: number | null;
  accession_number: string;
  url: string;
  file_path: string;
  processed_at: string | null;
  status: DocumentStatus;
};

export type ChunkMetadata = {
  doc_id: string;
  ticker: string;
  form_type: string;
  year: number;
  fiscal_year?: number;
  fiscal_quarter?: number;
  accession_number?: string;
  chunk_index: number;
  page: number | string;
};

export type Chunk = {
  id: string;
  text: string;
  distance: number;
  metadata: ChunkMetadata;
  source_url?: string;
};

export type ChatMessage =
  | { role: "user"; content: string }
  | { role: "assistant"; content: string; chunks: Chunk[] };

export type FormTypeFilter = "10-K" | "10-Q" | "TRANSCRIPT" | null;
