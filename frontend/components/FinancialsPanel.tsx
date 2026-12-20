"use client";

import { useId, useState, type FormEvent } from "react";
import { calculateFinancials, compareFinancials } from "@/lib/api";
import {
  CALCULATION_LABELS, type Calculation, type CalculationInput, type CalculationResult, type Comparison,
  type FinancialComparisonResult, type FiscalSelection,
} from "@/lib/financials";
import type { Company } from "@/lib/types";

const METRIC_LABELS = {
  revenue: "Revenue",
  gross_profit: "Gross profit",
  operating_income: "Operating income",
  net_income: "Net income",
};
const fieldClass = "mt-1 w-full rounded-md border border-[var(--border)] bg-white/5 px-3 py-2 text-sm";

function formatAmount(value: string, unit: string) {
  const [integer, fraction] = value.split(".");
  const formatted = integer.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${unit} ${formatted}${fraction ? `.${fraction}` : ""}`;
}

function CitedInput({ input }: { input: CalculationInput }) {
  const { fiscal_year, fiscal_quarter, start, end } = input.period;
  return (
    <article className="glass-card p-4 space-y-2">
      <h4 className="font-medium">
        {METRIC_LABELS[input.metric]} · FY{fiscal_year}{fiscal_quarter ? ` Q${fiscal_quarter}` : ""}
      </h4>
      <p className="text-lg font-semibold tabular-nums">{formatAmount(input.value, input.unit)}</p>
      <p className="text-xs text-[var(--muted)]">{start} to {end}</p>
      {input.derivation === "annual_minus_q3_ytd" && (
        <p className="text-xs">Calculated as the full fiscal year less the nine months through Q3.</p>
      )}
      <ul className="space-y-3 border-t border-[var(--border)] pt-3 text-xs">
        {input.facts.map((fact) => (
          <li key={`${fact.accession_number}-${fact.concept}-${fact.start}`} className="space-y-1">
            <p className="break-words">{fact.taxonomy}:{fact.concept} · {formatAmount(fact.value, fact.unit)}</p>
            <p className="text-[var(--muted)]">{fact.start} to {fact.end} · Filed {fact.filing_date}</p>
            <div className="flex flex-wrap gap-x-3 gap-y-1">
              <a className="citation underline" href={fact.filing_url} target="_blank" rel="noreferrer">
                {fact.form_type} · {fact.accession_number}
              </a>
              <a className="citation underline" href={fact.facts_url} target="_blank" rel="noreferrer">
                SEC XBRL concept
              </a>
            </div>
          </li>
        ))}
      </ul>
    </article>
  );
}

type CompanyDraft = { ticker: string; year: string; quarter: string };

function CompanyFields({
  company, onChange, tickerList, showPeriod = true,
}: {
  company: CompanyDraft;
  onChange: (company: CompanyDraft) => void;
  tickerList: string;
  showPeriod?: boolean;
}) {
  return (
    <div className="grid gap-3 sm:grid-cols-3">
      <label className="text-xs">
        SEC ticker
        <input className={fieldClass} value={company.ticker} list={tickerList} required maxLength={15}
          onChange={(event) => onChange({ ...company, ticker: event.target.value.toUpperCase() })} />
      </label>
      {showPeriod && (
        <>
          <label className="text-xs">
            Fiscal year
            <input className={fieldClass} type="number" min={1900} max={9998} required value={company.year}
              onChange={(event) => onChange({ ...company, year: event.target.value })} />
          </label>
          <label className="text-xs">
            Fiscal period
            <select className={fieldClass} value={company.quarter}
              onChange={(event) => onChange({ ...company, quarter: event.target.value })}>
              <option value="">Full fiscal year</option>
              <option value="1">Q1</option>
              <option value="2">Q2</option>
              <option value="3">Q3</option>
              <option value="4">Q4</option>
            </select>
          </label>
        </>
      )}
    </div>
  );
}

function CalculationCard({ result, sideBySide = false }: { result: CalculationResult; sideBySide?: boolean }) {
  return (
    <div className="min-w-0 space-y-3">
      <div className="glass-card p-4">
        <h4 className="text-sm font-semibold">{result.ticker} · {CALCULATION_LABELS[result.calculation]}</h4>
        <p className="mt-1 text-3xl font-semibold tabular-nums">{result.value}{result.unit}</p>
        {!sideBySide && (
          <p className="mt-2 text-xs text-[var(--muted)]">
            {result.comparison
              ? `${result.comparison === "qoq" ? "Quarter-over-quarter" : "Year-over-year"} · (Current − prior) ÷ prior × 100`
              : "Reported profit ÷ reported revenue × 100"}
          </p>
        )}
      </div>
      <div className={sideBySide ? "grid gap-3" : "grid gap-3 sm:grid-cols-2"}>
        {result.inputs.map((input) => <CitedInput key={input.role} input={input} />)}
      </div>
    </div>
  );
}

function toSelection(company: CompanyDraft): FiscalSelection {
  return {
    ticker: company.ticker.trim(),
    fiscal_year: Number(company.year),
    fiscal_quarter: company.quarter ? Number(company.quarter) : null,
  };
}

export function FinancialsPanel({ companies, compare = false }: { companies: Company[]; compare?: boolean }) {
  const tickerList = useId();
  const defaultYear = String(new Date().getFullYear() - 1);
  const firstTicker = companies[0]?.ticker ?? "MSFT";
  const [first, setFirst] = useState<CompanyDraft>({ ticker: firstTicker, year: defaultYear, quarter: "" });
  const [second, setSecond] = useState<CompanyDraft>({
    ticker: companies[1]?.ticker ?? (firstTicker === "AAPL" ? "MSFT" : "AAPL"), year: defaultYear, quarter: "",
  });
  const [separatePeriod, setSeparatePeriod] = useState(false);
  const [calculation, setCalculation] = useState<Calculation>("operating_margin");
  const [growthBasis, setGrowthBasis] = useState<Comparison>("yoy");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<CalculationResult | null>(null);
  const [comparisonResult, setComparisonResult] = useState<FinancialComparisonResult | null>(null);
  const [error, setError] = useState("");
  const effectiveSecond = separatePeriod ? second : { ...first, ticker: second.ticker };
  const allowQoq = calculation.endsWith("_growth") && Boolean(first.quarter) && (!compare || Boolean(effectiveSecond.quarter));

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    setError("");
    setResult(null);
    setComparisonResult(null);
    setBusy(true);
    const comparison = allowQoq ? growthBasis : "yoy";
    try {
      if (compare) {
        setComparisonResult(await compareFinancials({
          companies: [toSelection(first), toSelection(effectiveSecond)], calculation, comparison,
        }));
      } else {
        setResult(await calculateFinancials({ ...toSelection(first), calculation, comparison }));
      }
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Could not calculate from SEC facts.");
    } finally {
      setBusy(false);
    }
  }

  function changePeriodMode(checked: boolean) {
    if (checked) setSecond({ ...first, ticker: second.ticker });
    setSeparatePeriod(checked);
  }

  return (
    <section className="max-w-5xl space-y-4">
      <h3 className="text-lg font-semibold">{compare ? "Compare SEC financials" : "Financial calculations"}</h3>
      <form onSubmit={submit} className="glass-card p-4">
        <fieldset disabled={busy} className="space-y-4">
          <datalist id={tickerList}>
            {companies.map((company) => <option key={company.ticker} value={company.ticker}>{company.name}</option>)}
          </datalist>
          {compare && <h4 className="text-sm font-medium">Company A</h4>}
          <CompanyFields company={first} onChange={setFirst} tickerList={tickerList} />
          {compare && (
            <div className="space-y-2 border-t border-[var(--border)] pt-3">
              <h4 className="text-sm font-medium">Company B</h4>
              <CompanyFields company={second} onChange={setSecond} tickerList={tickerList} showPeriod={separatePeriod} />
              <label className="flex items-center gap-2 text-xs">
                <input type="checkbox" checked={separatePeriod} onChange={(event) => changePeriodMode(event.target.checked)} />
                Use a different fiscal period for Company B
              </label>
            </div>
          )}
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="text-xs">
              Calculation
              <select className={fieldClass} value={calculation}
                onChange={(event) => setCalculation(event.target.value as Calculation)}>
                {Object.entries(CALCULATION_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
              </select>
            </label>
            {allowQoq && (
              <label className="text-xs">
                Compare with
                <select className={fieldClass} value={growthBasis} onChange={(event) => setGrowthBasis(event.target.value as Comparison)}>
                  <option value="yoy">Same quarter last year</option>
                  <option value="qoq">Previous quarter</option>
                </select>
              </label>
            )}
            <button className="self-end rounded-md bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50" disabled={busy}>
              {busy ? "Retrieving SEC facts…" : compare ? "Compare companies" : "Calculate"}
            </button>
          </div>
        </fieldset>
      </form>
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      {result && <div aria-live="polite"><CalculationCard result={result} /></div>}
      {comparisonResult && (
        <div className="space-y-4" aria-live="polite">
          <div className="glass-card p-4">
            {comparisonResult.status === "aligned" ? (
              <>
                <p className="text-sm font-semibold">{comparisonResult.companies[0].ticker} − {comparisonResult.companies[1].ticker}</p>
                <p className="mt-1 text-2xl font-semibold tabular-nums">{comparisonResult.difference_percentage_points} percentage points</p>
                <p className="mt-1 text-xs text-[var(--muted)]">Difference calculated before rounding.</p>
                {comparisonResult.comparison && (
                  <p className="mt-1 text-xs text-[var(--muted)]">
                    {comparisonResult.comparison === "qoq" ? "Quarter-over-quarter growth" : "Year-over-year growth"}
                  </p>
                )}
              </>
            ) : (
              <>
                <p className="text-sm font-semibold">Comparison difference unavailable</p>
                <ul className="mt-2 space-y-1 text-sm text-amber-300">
                  {comparisonResult.issues.map((issue) => <li key={issue}>{issue}</li>)}
                </ul>
              </>
            )}
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            {comparisonResult.companies.map((side) => side.result ? (
              <CalculationCard key={side.ticker} result={side.result} sideBySide />
            ) : (
              <article key={side.ticker} className="glass-card p-4 space-y-2">
                <h4 className="font-semibold">{side.ticker} · FY{side.fiscal_year}{side.fiscal_quarter ? ` Q${side.fiscal_quarter}` : ""}</h4>
                <p className="text-sm text-amber-300">{side.error}</p>
              </article>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
