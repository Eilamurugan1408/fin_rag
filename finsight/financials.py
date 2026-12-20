import logging
import re
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, localcontext
from typing import Literal

from requests import RequestException

from finsight.ingestion import edgar_client

logger = logging.getLogger(__name__)

Calculation = Literal[
    "gross_margin", "operating_margin", "net_margin",
    "revenue_growth", "gross_profit_growth", "operating_income_growth", "net_income_growth",
]
Comparison = Literal["yoy", "qoq"]

_CONCEPTS = {
    "revenue": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "SalesRevenueNet"),
    "gross_profit": ("GrossProfit",),
    "operating_income": ("OperatingIncomeLoss",),
    "net_income": ("NetIncomeLoss",),
}
_MARGINS = {"gross_margin": "gross_profit", "operating_margin": "operating_income", "net_margin": "net_income"}
_QUARTER_DAYS = range(75, 106)
_YEAR_DAYS = range(350, 386)
_NINE_MONTH_DAYS = range(255, 296)
_ALIGNMENT_DAYS = 7


class CalculationUnavailable(ValueError):
    """The requested calculation has no unambiguous set of comparable reported facts."""


@dataclass(frozen=True)
class FiscalPeriod:
    year: int
    quarter: int | None

    @property
    def report_period(self) -> "FiscalPeriod":
        return FiscalPeriod(self.year, None) if self.quarter == 4 else self

    def previous(self, comparison: Comparison) -> "FiscalPeriod":
        if comparison == "yoy":
            return FiscalPeriod(self.year - 1, self.quarter)
        if self.quarter is None:
            raise CalculationUnavailable("Quarter-over-quarter growth requires a fiscal quarter.")
        if self.quarter == 1:
            return FiscalPeriod(self.year - 1, 4)
        return FiscalPeriod(self.year, self.quarter - 1)


@dataclass(frozen=True)
class Fact:
    concept: str
    unit: str
    value: Decimal
    start: date
    end: date
    accession: str
    form: str
    filed: str
    url: str

    def citation(self, cik: str) -> dict:
        return {
            "taxonomy": "us-gaap",
            "concept": self.concept,
            "unit": self.unit,
            "value": format(self.value, "f"),
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "accession_number": self.accession,
            "form_type": self.form,
            "filing_date": self.filed,
            "filing_url": self.url,
            "facts_url": f"https://data.sec.gov/api/xbrl/companyconcept/CIK{cik}/us-gaap/{self.concept}.json",
        }


@dataclass(frozen=True)
class Figure:
    concept: str
    unit: str
    value: Decimal
    start: date
    end: date
    facts: tuple[Fact, ...]

    def input(self, metric: str, role: str, period: FiscalPeriod, cik: str) -> dict:
        return {
            "metric": metric,
            "role": role,
            "value": format(self.value, "f"),
            "unit": self.unit,
            "period": {
                "fiscal_year": period.year, "fiscal_quarter": period.quarter,
                "start": self.start.isoformat(), "end": self.end.isoformat(),
            },
            "derivation": "reported" if len(self.facts) == 1 else "annual_minus_q3_ytd",
            "facts": [fact.citation(cik) for fact in self.facts],
        }


def _filing_period(row: dict) -> FiscalPeriod | None:
    focus = row.get("fp")
    year = row.get("fy")
    if not isinstance(year, int):
        return None
    if focus == "FY" and row.get("form") == "10-K":
        return FiscalPeriod(year, None)
    if focus in ("Q1", "Q2", "Q3") and row.get("form") == "10-Q":
        return FiscalPeriod(year, int(focus[1:]))
    return None


def _load_facts(cik: str, periods: set[FiscalPeriod], concepts: set[str]) -> dict[FiscalPeriod, list[Fact]]:
    company = edgar_client.fetch_company_facts(cik)
    taxonomy = company["facts"].get("us-gaap", {})
    rows = defaultdict(list)
    for concept in concepts:
        for unit, observations in taxonomy.get(concept, {}).get("units", {}).items():
            if not re.fullmatch(r"[A-Z]{3}", unit):
                continue
            for observation in observations:
                period = _filing_period(observation)
                accession = observation.get("accn", "")
                if period in periods and re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession):
                    rows[period].append((concept, unit, observation))

    accessions = {row["accn"] for observations in rows.values() for _, _, row in observations}
    reports = edgar_client.find_filing_reports(cik, accessions, min(period.year for period in periods))
    selected = {}
    for period, observations in rows.items():
        facts = []
        for concept, unit, row in observations:
            report = reports.get(row["accn"])
            # SEC fy/fp describe the filing. An observation may cover a comparative
            # period, so require the fact to end on this accession's report date.
            if not report or report["form"] != row["form"] or row.get("end") != report["report_date"]:
                continue
            try:
                start, end = date.fromisoformat(row["start"]), date.fromisoformat(row["end"])
                value = Decimal(str(row["val"]))
            except (KeyError, TypeError, ValueError, InvalidOperation):
                continue
            if start < end and value.is_finite():
                facts.append(Fact(
                    concept, unit, value, start, end, row["accn"], report["form"], report["filing_date"], report["url"],
                ))
        if facts:
            if len({fact.end for fact in facts}) != 1:
                raise CalculationUnavailable("SEC filings report different end dates for the requested fiscal period.")
            accession = max(facts, key=lambda fact: (fact.filed, fact.accession)).accession
            selected[period] = [fact for fact in facts if fact.accession == accession]
    return selected


def _reported(facts: list[Fact], concepts: tuple[str, ...], days: range) -> list[Figure]:
    groups = defaultdict(set)
    for fact in facts:
        if fact.concept in concepts and (fact.end - fact.start).days + 1 in days:
            groups[(fact.concept, fact.unit, fact.start, fact.end)].add(fact)
    return [
        Figure(fact.concept, fact.unit, fact.value, fact.start, fact.end, (fact,))
        for group in groups.values() if len(group) == 1
        for fact in group
    ]


def _figures(facts: dict[FiscalPeriod, list[Fact]], period: FiscalPeriod, metric: str) -> list[Figure]:
    concepts = _CONCEPTS[metric]
    filing_facts = facts.get(period.report_period, [])
    days = _YEAR_DAYS if period.quarter is None else _QUARTER_DAYS
    figures = _reported(filing_facts, concepts, days)
    if period.quarter == 4:
        annuals = _reported(filing_facts, concepts, _YEAR_DAYS)
        cumulative = _reported(facts.get(FiscalPeriod(period.year, 3), []), concepts, _NINE_MONTH_DAYS)
        for annual in annuals:
            for ytd in cumulative:
                if (
                    (annual.concept, annual.unit, annual.start) == (ytd.concept, ytd.unit, ytd.start)
                    and (annual.end - ytd.end).days in _QUARTER_DAYS
                ):
                    figures.append(Figure(
                        annual.concept, annual.unit, annual.value - ytd.value,
                        ytd.end + timedelta(days=1), annual.end, annual.facts + ytd.facts,
                    ))
    return figures


def _pair(first: list[Figure], second: list[Figure], first_metric: str, second_metric: str, margin: bool):
    if not first or not second:
        raise CalculationUnavailable("Required SEC facts are unavailable for the requested fiscal period.")
    matching_units = {figure.unit for figure in first} & {figure.unit for figure in second}
    if not matching_units:
        raise CalculationUnavailable("The reported figures use incompatible currency units.")

    pairs = [
        (a, b) for a in first for b in second
        if a.unit == b.unit
        and ((a.start, a.end) == (b.start, b.end) if margin else a.concept == b.concept)
    ]
    if not pairs:
        raise CalculationUnavailable("No reported facts share the required period, concept and unit.")

    def priority(pair):
        a, b = pair
        return len(a.facts) + len(b.facts), _CONCEPTS[first_metric].index(a.concept), _CONCEPTS[second_metric].index(b.concept)

    best_priority = min(map(priority, pairs))
    best = [pair for pair in pairs if priority(pair) == best_priority]
    if len(best) != 1:
        raise CalculationUnavailable("SEC reported multiple matching figures with ambiguous periods or units.")
    return best[0]


def _calculate(
    ticker: str, calculation: Calculation, fiscal_year: int,
    fiscal_quarter: int | None = None, comparison: Comparison = "yoy",
) -> tuple[dict, Decimal]:
    ticker = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.-]{0,14}", ticker):
        raise CalculationUnavailable("Enter a valid SEC ticker symbol.")
    current = FiscalPeriod(fiscal_year, fiscal_quarter)
    margin = calculation in _MARGINS
    prior = current if margin else current.previous(comparison)
    first_metric = _MARGINS[calculation] if margin else calculation.removesuffix("_growth")
    second_metric = "revenue" if margin else first_metric
    periods = {period.report_period for period in (current, prior)}
    periods.update(FiscalPeriod(period.year, 3) for period in (current, prior) if period.quarter == 4)
    try:
        cik = edgar_client.get_cik_for_ticker(ticker)
    except ValueError as exc:
        raise CalculationUnavailable(str(exc)) from exc
    facts = _load_facts(cik, periods, set(_CONCEPTS[first_metric] + _CONCEPTS[second_metric]))

    with localcontext() as context:
        context.prec = 50
        first, second = _pair(
            _figures(facts, current, first_metric), _figures(facts, prior, second_metric),
            first_metric, second_metric, margin,
        )
        if second.value == 0:
            raise CalculationUnavailable("The reported denominator is zero.")
        ratio = first.value / second.value if margin else (first.value - second.value) / second.value
        percentage = ratio * 100
        display_value = _format_percentage(percentage)

    roles = ("numerator", "denominator") if margin else ("current", "prior")
    return {
        "ticker": ticker,
        "calculation": calculation,
        "comparison": None if margin else comparison,
        "value": display_value,
        "unit": "%",
        "inputs": [first.input(first_metric, roles[0], current, cik), second.input(second_metric, roles[1], prior, cik)],
    }, percentage


def _format_percentage(value: Decimal) -> str:
    rounded = value.quantize(Decimal("0.01"))
    return format(rounded, "f") if rounded else "0.00"


def calculate(
    ticker: str, calculation: Calculation, fiscal_year: int,
    fiscal_quarter: int | None = None, comparison: Comparison = "yoy",
) -> dict:
    result, _ = _calculate(ticker, calculation, fiscal_year, fiscal_quarter, comparison)
    return result


@dataclass(frozen=True)
class CompanyPeriod:
    ticker: str
    fiscal_year: int
    fiscal_quarter: int | None


def _alignment_issues(first: dict, second: dict) -> list[str]:
    pairs = list(zip(first["inputs"], second["inputs"], strict=True))
    issues = []
    if any(a["unit"] != b["unit"] for a, b in pairs):
        issues.append("The companies reported the inputs in different currency units.")

    # Margin inputs share one period. Growth requires both current and prior periods to align.
    for first_input, second_input in pairs if first["comparison"] is not None else pairs[:1]:
        a, b = first_input["period"], second_input["period"]
        label = "Prior periods" if first_input["role"] == "prior" else "Selected periods"
        if (a["fiscal_quarter"] is None) != (b["fiscal_quarter"] is None):
            issues.append(f"{label} mix a full fiscal year with a fiscal quarter.")
        elif any(
            abs((date.fromisoformat(a[boundary]) - date.fromisoformat(b[boundary])).days) > _ALIGNMENT_DAYS
            for boundary in ("start", "end")
        ):
            issues.append(f"{label} have start or end dates more than {_ALIGNMENT_DAYS} days apart.")
    return issues


def compare_companies(
    companies: tuple[CompanyPeriod, CompanyPeriod], calculation: Calculation, comparison: Comparison = "yoy",
) -> dict:
    tickers = [company.ticker.strip().upper() for company in companies]
    if tickers[0] == tickers[1]:
        raise CalculationUnavailable("Choose two different SEC ticker symbols.")

    results = []
    percentages = []
    for company, ticker in zip(companies, tickers, strict=True):
        result, error = None, None
        try:
            result, percentage = _calculate(ticker, calculation, company.fiscal_year, company.fiscal_quarter, comparison)
            percentages.append(percentage)
        except CalculationUnavailable as exc:
            error = str(exc)
        except (edgar_client.SECRequestError, RequestException, RuntimeError) as exc:
            logger.warning("Unable to load SEC XBRL data for %s: %s", ticker, exc)
            error = "Unable to retrieve SEC XBRL data."
        results.append({
            "ticker": ticker, "fiscal_year": company.fiscal_year, "fiscal_quarter": company.fiscal_quarter,
            "result": result, "error": error,
        })

    difference = None
    if len(percentages) < 2:
        status = "unavailable"
        issues = ["A difference requires a result for both companies."]
    else:
        issues = _alignment_issues(results[0]["result"], results[1]["result"])
        status = "incompatible" if issues else "aligned"
        if not issues:
            with localcontext() as context:
                context.prec = 50
                difference = _format_percentage(percentages[0] - percentages[1])

    return {
        "calculation": calculation,
        "comparison": None if calculation in _MARGINS else comparison,
        "status": status,
        "issues": issues,
        "difference_percentage_points": difference,
        "companies": results,
    }
