export const CALCULATION_LABELS = {
  gross_margin: "Gross margin",
  operating_margin: "Operating margin",
  net_margin: "Net margin",
  revenue_growth: "Revenue growth",
  gross_profit_growth: "Gross profit growth",
  operating_income_growth: "Operating income growth",
  net_income_growth: "Net income growth",
};

export type Calculation = keyof typeof CALCULATION_LABELS;
export type Comparison = "yoy" | "qoq";

export type FiscalSelection = {
  ticker: string;
  fiscal_year: number;
  fiscal_quarter: number | null;
};

export type CalculationRequest = FiscalSelection & {
  calculation: Calculation;
  comparison: Comparison;
};

export type FinancialComparisonRequest = {
  companies: [FiscalSelection, FiscalSelection];
  calculation: Calculation;
  comparison: Comparison;
};

export type SourceFact = {
  taxonomy: string;
  concept: string;
  value: string;
  unit: string;
  start: string;
  end: string;
  accession_number: string;
  form_type: string;
  filing_date: string;
  filing_url: string;
  facts_url: string;
};

export type CalculationInput = {
  metric: "revenue" | "gross_profit" | "operating_income" | "net_income";
  role: "numerator" | "denominator" | "current" | "prior";
  value: string;
  unit: string;
  period: { fiscal_year: number; fiscal_quarter: number | null; start: string; end: string };
  derivation: "reported" | "annual_minus_q3_ytd";
  facts: SourceFact[];
};

export type CalculationResult = {
  ticker: string;
  calculation: Calculation;
  comparison: Comparison | null;
  value: string;
  unit: "%";
  inputs: [CalculationInput, CalculationInput];
};

export type FinancialComparisonResult = {
  calculation: Calculation;
  comparison: Comparison | null;
  status: "aligned" | "incompatible" | "unavailable";
  issues: string[];
  difference_percentage_points: string | null;
  companies: Array<FiscalSelection & { result: CalculationResult | null; error: string | null }>;
};
