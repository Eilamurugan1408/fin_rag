import re
from collections import Counter
from datetime import date
from fractions import Fraction
from unicodedata import normalize

ABSTENTION = "Insufficient data in index."
PARTIAL_ANSWER = "Insufficient data for the remaining details."

_SCALE = {
    "thousand": 10**3, "k": 10**3,
    "million": 10**6, "m": 10**6, "mn": 10**6, "mm": 10**6,
    "billion": 10**9, "b": 10**9, "bn": 10**9,
    "trillion": 10**12, "t": 10**12, "tn": 10**12,
}
_SCALE_NAMES = "|".join(_SCALE)
_QUANTITY = re.compile(
    r"(?<![\w.,])(?P<negative>\()?(?P<sign>[+-])?"
    r"(?:(?P<currency>USD|EUR|GBP|CAD|AUD|JPY|\$|€|£|¥)\s*)?"
    r"(?P<number>(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)"
    rf"(?:\s*(?P<scale>{_SCALE_NAMES})\b)?"
    r"(?:\s*(?P<unit>percentage points?|basis points?|percent\b|%|bps\b|"
    r"per share\b|shares?\b|customers?\b|subscribers?\b|employees?\b|seats?\b|units?\b|times\b|[x×]))?"
    r"(?P<close>\))?(?!\w|[.,]\d)",
    re.IGNORECASE,
)
_DIGIT_WORDS = re.compile(
    r"\b(?:zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|"
    r"forty|fifty|sixty|seventy|eighty|ninety|hundred)\b"
    r"(?:[\s-]+\w+){0,3}\s+(?:percent|percentage points?|basis points?|"
    r"thousand|million|billion|trillion|dollars?|euros?|pounds?|"
    r"shares?|subscribers?|employees?|seats?|customers?)\b",
    re.IGNORECASE,
)
_FISCAL_YEAR = re.compile(r"\b(?:FY\s*|fiscal year\s+)(\d{4})\b", re.IGNORECASE)
_QUARTER = re.compile(r"\b(?:Q([1-4])|(first|second|third|fourth)\s+(?:fiscal\s+)?quarter)\b", re.IGNORECASE)
_ORDINAL_QUARTERS = {"first": 1, "second": 2, "third": 3, "fourth": 4}
_MONTHS = {name: number for number, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1,
)}
_DATE = re.compile(
    r"\b(?:(?P<iso>\d{4}-\d{2}-\d{2})|"
    r"(?P<month>Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|"
    r"Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+(?P<day>\d{1,2}),?\s+(?P<year>\d{4}))\b",
    re.IGNORECASE,
)
_COMPARISON_BASELINE = re.compile(
    r"\b(?:from|over|versus|compared (?:to|with))\s+"
    r"(?:(?:the\s+)?(?:prior|previous|last)\s+(?:fiscal\s+)?(?:year|quarter|period)|"
    r"(?:a|one)\s+(?:year|quarter)\s+earlier)(?=\s*(?:[.!?](?:\s|$)|$))",
    re.IGNORECASE,
)
_RELATIVE_PERIOD = re.compile(
    r"\b(?:(?:prior|previous|last|next|following|upcoming)[\s-]+(?:fiscal[\s-]+)?(?:year|quarter|period)|"
    r"(?:a|one)\s+(?:year|quarter)\s+(?:earlier|later)|(?:year|quarter)[\s-]+ago)\b",
    re.IGNORECASE,
)
_LONGER_THAN_QUARTER = re.compile(
    r"\b(?:year[\s-]to[\s-]date|full (?:fiscal )?year|(?:six|nine|twelve|6|9|12) months ended|"
    r"(?:fiscal )?year ended)\b",
    re.IGNORECASE,
)


def _quantity(match: re.Match) -> tuple[Fraction, str] | None:
    currency = (match["currency"] or "").upper()
    unit = (match["unit"] or "").lower()
    if not (currency or unit) or bool(match["negative"]) != bool(match["close"]):
        return None
    if currency and unit not in ("", "per share"):
        return None
    value = Fraction(match["number"].replace(",", "")) * _SCALE.get((match["scale"] or "").lower(), 1)
    if match["sign"] == "-" or match["negative"]:
        value = -value
    if currency:
        return value, f"{currency} {unit}".strip()
    if unit == "per share":
        return None
    if unit in ("%", "percent"):
        return value, "percent"
    if unit in ("basis point", "basis points", "bps"):
        return value / 100, "percentage point"
    if unit in ("x", "×", "times"):
        return value, "times"
    return value, unit.removesuffix("s")


def _quantities(evidence: str) -> Counter | None:
    text = normalize("NFKC", evidence).replace("−", "-")
    text = _DATE.sub(" ", _FISCAL_YEAR.sub(" ", _QUARTER.sub(" ", text)))
    amounts = Counter()
    for match in _QUANTITY.finditer(text):
        amount = _quantity(match)
        if amount is None:
            return None
        amounts[amount] += 1
    remaining = _QUANTITY.sub(" ", text)
    if re.search(r"\d", remaining) or _DIGIT_WORDS.search(remaining):
        return None
    return amounts


def _declared_quantities(values: list[str]) -> Counter | None:
    amounts = Counter()
    for value in values:
        match = _QUANTITY.fullmatch(normalize("NFKC", value).replace("−", "-").strip())
        amount = _quantity(match) if match else None
        if amount is None:
            return None
        amounts[amount] += 1
    return amounts


def _period_markers(text: str) -> tuple[set[int], set[int], set[str]]:
    years = {int(match[1]) for match in _FISCAL_YEAR.finditer(text)}
    quarters = {
        int(match[1]) if match[1] else _ORDINAL_QUARTERS[match[2].lower()]
        for match in _QUARTER.finditer(text)
    }
    dates = set()
    for match in _DATE.finditer(text):
        try:
            value = date.fromisoformat(match["iso"]) if match["iso"] else date(
                int(match["year"]), _MONTHS[match["month"][:3].lower()], int(match["day"]),
            )
            dates.add(value.isoformat())
        except ValueError:
            dates.add(match[0])
    return years, quarters, dates


def _period_is_supported(period: str, evidence: str, chunk: dict) -> bool:
    metadata = chunk["metadata"]
    year, quarter = metadata.get("fiscal_year"), metadata.get("fiscal_quarter")
    if year is None:
        return False
    expected = f"FY{year}" + (f" Q{quarter}" if quarter is not None else "")
    if " ".join(period.upper().split()) != expected:
        return False
    if _RELATIVE_PERIOD.search(_COMPARISON_BASELINE.sub("", evidence)):
        return False
    if quarter is not None and _LONGER_THAN_QUARTER.search(evidence):
        return False

    report_date = metadata.get("report_date")

    def agrees(text):
        years, quarters, dates = _period_markers(text)
        consistent = years <= {year} and quarters <= {quarter} and dates <= {report_date}
        anchored = (year in years and (quarter is None or quarter in quarters)) or report_date in dates
        return consistent, anchored

    consistent, anchored = agrees(evidence)
    if not consistent:
        return False
    # A dated statement or a labelled reporting period can stand alone. Otherwise,
    # require the passage context to name one consistent period.
    if anchored:
        return True
    if _RELATIVE_PERIOD.search(_COMPARISON_BASELINE.sub("", chunk["text"])):
        return False
    context_consistent, context_anchored = agrees(chunk["text"])
    return context_consistent and context_anchored


def _verified_claim(claim, chunks: list[dict]) -> str | None:
    if not isinstance(claim, dict):
        return None
    source, evidence, values, period = (claim.get(key) for key in ("source", "evidence", "values", "period"))
    if type(source) is not int or not 1 <= source <= len(chunks) or not isinstance(evidence, str):
        return None
    if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
        return None
    chunk = chunks[source - 1]
    evidence = " ".join(evidence.split())
    sentences = re.split(r"(?<=[.!?])\s+|\n\s*\n", chunk["text"])
    if not evidence or re.search(r"\[source\s*:", evidence, re.IGNORECASE):
        return None
    if evidence not in (" ".join(sentence.split()) for sentence in sentences):
        return None

    quantities = _quantities(evidence)
    if quantities is None or quantities != _declared_quantities(values):
        return None
    if quantities:
        if not isinstance(period, str) or not _period_is_supported(period, evidence, chunk):
            return None
        evidence = f"{' '.join(period.upper().split())}. {evidence}"
    return f"- {evidence} [Source: {source}]"


def verified_answer(proposal, chunks: list[dict]) -> list[str]:
    """Return only verified, source-attributed excerpts and the appropriate abstention note."""
    if not isinstance(proposal, dict) or not isinstance(proposal.get("claims"), list):
        return [ABSTENTION]
    claims = proposal["claims"]
    verified = [_verified_claim(claim, chunks) for claim in claims]
    answer = list(dict.fromkeys(claim for claim in verified if claim is not None))
    if not answer:
        return [ABSTENTION]
    if proposal.get("partial") is not False or None in verified:
        answer.append(PARTIAL_ANSWER)
    return answer
