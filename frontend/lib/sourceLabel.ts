import type { ChunkMetadata } from "./types";

export function formatSourceLabel(metadata: ChunkMetadata): string {
  const year = metadata.fiscal_year ? `FY${metadata.fiscal_year}` : metadata.year;
  const quarter = metadata.fiscal_quarter ? ` Q${metadata.fiscal_quarter}` : "";
  return `${metadata.ticker} ${year}${quarter} ${metadata.form_type}`;
}
