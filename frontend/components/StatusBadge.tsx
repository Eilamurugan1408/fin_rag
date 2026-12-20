import type { DocumentStatus } from "@/lib/types";

const LABELS: Record<DocumentStatus, string> = {
  PROCESSED: "PROCESSED",
  PENDING: "PENDING",
  FAILED: "FAILED",
};

const CLASSES: Record<DocumentStatus, string> = {
  PROCESSED: "badge-processed",
  PENDING: "badge-pending",
  FAILED: "badge-failed",
};

export function StatusBadge({ status }: { status: DocumentStatus }) {
  return <span className={`badge ${CLASSES[status]}`}>{LABELS[status]}</span>;
}
