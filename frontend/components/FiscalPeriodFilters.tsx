type Props = {
  year: string;
  quarter: string;
  onYearChange: (year: string) => void;
  onQuarterChange: (quarter: string) => void;
};

export function FiscalPeriodFilters({ year, quarter, onYearChange, onQuarterChange }: Props) {
  const fieldClass = "bg-white/5 border border-[var(--border)] rounded-md px-3 py-1.5 text-sm w-full";

  return (
    <>
      <label className="text-xs">
        Fiscal year
        <input
          type="number"
          min={1900}
          max={9998}
          placeholder="Any year"
          className={fieldClass}
          value={year}
          onChange={(event) => onYearChange(event.target.value)}
        />
      </label>
      <label className="text-xs">
        Fiscal quarter
        <select className={fieldClass} value={quarter} onChange={(event) => onQuarterChange(event.target.value)}>
          <option value="">Any quarter</option>
          <option value="1">Q1</option>
          <option value="2">Q2</option>
          <option value="3">Q3</option>
          <option value="4">Q4</option>
        </select>
      </label>
    </>
  );
}
