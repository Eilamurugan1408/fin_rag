"use client";

import { useEffect, useRef, useState } from "react";
import { getIngestionJobs, retryIngestionJob } from "@/lib/api";
import type { IngestionJob } from "@/lib/types";

const STATUS_CLASS = {
  queued: "badge-pending",
  running: "badge-pending",
  succeeded: "badge-processed",
  failed: "badge-failed",
};

export function IngestionJobs({ refreshKey, onCompleted }: { refreshKey: number; onCompleted: () => void }) {
  const [jobs, setJobs] = useState<IngestionJob[]>([]);
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState(false);
  const [revision, setRevision] = useState(0);
  const previousJobs = useRef<IngestionJob[]>([]);

  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;

    async function refresh() {
      try {
        const result = await getIngestionJobs();
        if (!active) return;
        const completed = result.some((job) =>
          job.status === "succeeded" &&
          !previousJobs.current.some((previous) => previous.id === job.id && previous.status === "succeeded")
        );
        previousJobs.current = result;
        setJobs(result);
        setError("");
        if (completed) onCompleted();
      } catch {
        if (active) setError("Could not load ingestion jobs.");
      } finally {
        if (active) timer = setTimeout(refresh, 2000);
      }
    }

    void refresh();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [refreshKey, revision, onCompleted]);

  async function retry(id: string) {
    setRetrying(true);
    try {
      await retryIngestionJob(id);
      setRevision((value) => value + 1);
    } catch {
      setError("Could not retry the ingestion job.");
    } finally {
      setRetrying(false);
    }
  }

  return (
    <section>
      <h2 className="text-[var(--accent-a)] text-lg font-semibold border-b border-[var(--border)] pb-2 mb-3">
        Ingestion jobs
      </h2>
      {error && <p className="text-red-400 text-xs mb-2" role="alert">{error}</p>}
      {!jobs.length && !error && <p className="text-xs text-[var(--muted)]">No recent imports.</p>}
      <div className="space-y-2">
        {jobs.map((job) => (
          <article key={job.id} className="glass-card p-3 text-xs space-y-1">
            <div className="flex flex-wrap items-center justify-between gap-1">
              <strong>{job.ticker} {job.form_type} FY{job.fiscal_year}{job.fiscal_quarter ? ` Q${job.fiscal_quarter}` : ""}</strong>
              <span className={`badge capitalize ${STATUS_CLASS[job.status]}`}>
                {job.status === "queued" && job.last_error ? "Retry scheduled" : job.status}
              </span>
            </div>
            {job.status === "succeeded" && (
              <p className="text-[var(--muted)]">{job.document_ids.length} indexed</p>
            )}
            {job.last_error && <p className="text-[var(--muted)] break-words">{job.last_error}</p>}
            {job.status === "failed" && (
              <button
                className="text-[var(--accent-a)] underline disabled:opacity-50"
                disabled={retrying}
                onClick={() => void retry(job.id)}
              >
                Retry import
              </button>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
