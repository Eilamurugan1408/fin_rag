import re
import time
import requests
import json
import logging
from decimal import Decimal
from pathlib import Path
from typing import Dict, Any, Iterator
from urllib.parse import quote
from xml.etree import ElementTree

from bs4 import BeautifulSoup, SoupStrainer
from finsight.config import SEC_USER_AGENT, RAW_CACHE_DIR
from finsight.ingestion.files import write_file_atomically

logger = logging.getLogger(__name__)

# SEC rate limit: max 10 requests per second. We will enforce 0.2 seconds sleep between requests (5 req/sec).
LAST_REQ_TIME = 0.0
RATE_LIMIT_SLEEP = 0.2

# Retry policy for transient SEC failures (5xx, timeouts, connection errors).
MAX_RETRIES = 3
RETRY_BACKOFF_BASE = 1.0  # seconds; doubles each retry (1s, 2s, 4s)

# Status codes worth retrying: rate-limiting and server-side failures.
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

class SECRequestError(Exception):
    """Raised when a SEC EDGAR request fails after all retries are exhausted."""

def _sec_request(url: str) -> requests.Response:
    """
    Make an HTTP GET request to the SEC EDGAR system with proper headers, rate limiting,
    and exponential backoff retries on transient failures (429/5xx/timeouts/connection errors).
    Non-retryable client errors (e.g. 404) fail immediately.
    """
    global LAST_REQ_TIME

    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):
        # Enforce rate limit
        elapsed = time.time() - LAST_REQ_TIME
        if elapsed < RATE_LIMIT_SLEEP:
            time.sleep(RATE_LIMIT_SLEEP - elapsed)

        headers = {
            "User-Agent": SEC_USER_AGENT,
            "Accept-Encoding": "gzip, deflate"
        }

        logger.info(f"Fetching SEC URL (attempt {attempt}/{MAX_RETRIES}): {url}")
        try:
            response = requests.get(url, headers=headers, timeout=15)
        except (requests.ConnectionError, requests.Timeout) as e:
            LAST_REQ_TIME = time.time()
            last_error = e
            logger.warning(f"SEC request network error on attempt {attempt}/{MAX_RETRIES}: {e}")
        else:
            LAST_REQ_TIME = time.time()

            if response.status_code == 200:
                return response

            if response.status_code not in RETRYABLE_STATUS_CODES:
                logger.error(f"SEC request failed with non-retryable status. Status: {response.status_code}, Body: {response.text[:200]}")
                response.raise_for_status()

            last_error = requests.HTTPError(f"{response.status_code} error for url: {url}")
            logger.warning(f"SEC request failed with retryable status {response.status_code} on attempt {attempt}/{MAX_RETRIES}: {response.text[:200]}")

        if attempt < MAX_RETRIES:
            backoff = RETRY_BACKOFF_BASE * (2 ** (attempt - 1))
            logger.info(f"Retrying SEC request in {backoff:.1f}s...")
            time.sleep(backoff)

    raise SECRequestError(f"SEC request to {url} failed after {MAX_RETRIES} attempts: {last_error}") from last_error

def get_cik_mapping() -> Dict[str, str]:
    """Fetches company tickers list from SEC and maps tickers to CIKs."""
    url = "https://www.sec.gov/files/company_tickers.json"
    cache_file = RAW_CACHE_DIR / "company_tickers.json"
    
    # Use cached company list if it is less than 24 hours old
    if cache_file.exists() and (time.time() - cache_file.stat().st_mtime < 86400):
        try:
            with open(cache_file, "r") as f:
                data = json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read cached tickers: {e}")
            data = None
    else:
        data = None
        
    if not data:
        try:
            resp = _sec_request(url)
            data = resp.json()
            with open(cache_file, "w") as f:
                json.dump(data, f)
        except Exception as e:
            logger.error(f"Failed to fetch ticker-CIK mapping from SEC: {e}")
            # Try loading stale cache if available
            if cache_file.exists():
                with open(cache_file, "r") as f:
                    data = json.load(f)
            else:
                raise RuntimeError("Could not obtain ticker CIK mapping.") from e

    # Build mapping (Ticker -> Padded CIK)
    mapping = {}
    for item in data.values():
        ticker = item["ticker"].upper()
        cik = str(item["cik_str"]).zfill(10)
        mapping[ticker] = cik
    return mapping

def get_cik_for_ticker(ticker: str) -> str:
    """Lookup CIK for a given ticker."""
    mapping = get_cik_mapping()
    cik = mapping.get(ticker.upper())
    if not cik:
        raise ValueError(f"Ticker {ticker} not found in SEC EDGAR mapping.")
    return cik

def get_company_name_from_sec(ticker: str) -> str:
    """Gets company official name for a ticker."""
    url = "https://www.sec.gov/files/company_tickers.json"
    try:
        mapping = get_cik_mapping()
        # Re-query mapping raw
        cache_file = RAW_CACHE_DIR / "company_tickers.json"
        with open(cache_file, "r") as f:
            data = json.load(f)
        for item in data.values():
            if item["ticker"].upper() == ticker.upper():
                return item["title"]
    except Exception as e:
        logger.warning(f"Failed to get company name: {e}")
    return f"{ticker.upper()} Corp"

def fetch_submissions(cik: str) -> Dict[str, Any]:
    """Fetch all submissions for a company CIK from SEC."""
    url = f"https://data.sec.gov/submissions/CIK{cik}.json"
    resp = _sec_request(url)
    return resp.json()


def fetch_company_facts(cik: str) -> Dict[str, Any]:
    """Cache the SEC's reported facts and preserve JSON decimal precision."""
    cik = str(int(cik)).zfill(10)
    path = RAW_CACHE_DIR / f"xbrl-{cik}.json"
    try:
        if time.time() - path.stat().st_mtime < 3600:
            return json.loads(path.read_bytes(), parse_float=Decimal)
    except (OSError, ValueError):
        pass

    response = _sec_request(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json")
    try:
        facts = json.loads(response.content, parse_float=Decimal)
    except ValueError as exc:
        raise SECRequestError("SEC Company Facts returned invalid JSON.") from exc
    if not isinstance(facts, dict) or not isinstance(facts.get("facts"), dict):
        raise SECRequestError("SEC Company Facts returned an unexpected response.")
    path.parent.mkdir(parents=True, exist_ok=True)
    write_file_atomically(path, response.content)
    return facts

def _filing_batches(submissions: Dict[str, Any], fiscal_year: int) -> Iterator[Dict[str, Any]]:
    filings = submissions.get("filings", {})
    yield filings.get("recent", {})
    for archive in filings.get("files", []):
        if archive.get("filingTo", "") and archive["filingTo"] < f"{fiscal_year - 1}-01-01":
            continue
        yield _sec_request(f"https://data.sec.gov/submissions/{archive['name']}").json()


def find_filing_reports(cik: str, accessions: set[str], first_fiscal_year: int) -> Dict[str, Dict[str, str]]:
    """Resolve accession numbers to the SEC report dates and filing URLs."""
    remaining = set(accessions)
    reports = {}
    if not remaining:
        return reports
    for batch in _filing_batches(fetch_submissions(cik), first_fiscal_year):
        for index, accession in enumerate(batch.get("accessionNumber", [])):
            if accession not in remaining:
                continue
            report_dates = batch.get("reportDate", [])
            report_date = report_dates[index] if index < len(report_dates) else None
            if not report_date:
                continue
            primary = quote(batch["primaryDocument"][index] or f"{accession}-index.htm", safe="")
            reports[accession] = {
                "form": batch["form"][index],
                "report_date": report_date,
                "filing_date": batch["filingDate"][index],
                "url": f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/{primary}",
            }
            remaining.remove(accession)
        if not remaining:
            break
    return reports


def _normalize_fiscal_focus(facts: Dict[str, str]) -> tuple[int | None, str | None]:
    year = facts.get("documentfiscalyearfocus", "")
    period = facts.get("documentfiscalperiodfocus", "").upper()
    return (int(year) if re.fullmatch(r"[0-9]{4}", year) else None, period or None)


def _read_fiscal_focus(path: Path, archive_url: str) -> tuple[int | None, str | None]:
    """Read the filing's fiscal labels from inline tags or the standalone XBRL instance."""
    soup = BeautifulSoup(
        path.read_text(encoding="utf-8"), "html.parser",
        parse_only=SoupStrainer(["ix:nonnumeric", "ix:nonfraction"]),
    )
    facts = {
        tag["name"].split(":")[-1].lower(): tag.get_text(strip=True)
        for tag in soup.find_all(attrs={"name": True})
        if tag["name"].lower().startswith("dei:")
    }
    year, period = _normalize_fiscal_focus(facts)
    if year is not None and period is not None:
        return year, period

    xml_path = path.with_suffix(".xbrl.xml")
    try:
        if not xml_path.is_file():
            summary = ElementTree.fromstring(_sec_request(f"{archive_url}/FilingSummary.xml").text)
            instance = next((report.get("instance", "") for report in summary.iter("Report")
                             if report.get("instance", "").endswith(".xml")), None)
            if instance is None:
                return year, period
            _cache_filing(xml_path, f"{archive_url}/{quote(instance, safe='')}")
        root = ElementTree.parse(xml_path).getroot()
    except (SECRequestError, requests.RequestException, ElementTree.ParseError) as exc:
        logger.warning("Could not read fiscal period for %s: %s", path.name, exc)
        return year, period

    return _normalize_fiscal_focus({
        fact.tag.rsplit("}", 1)[-1].lower(): (fact.text or "").strip()
        for fact in root
        if "/dei/" in fact.tag
    })


def _cache_filing(path: Path, url: str) -> None:
    if path.is_file():
        return
    write_file_atomically(path, _sec_request(url).text.encode("utf-8"))


def download_filings(
    cik: str, form_type: str, fiscal_year: int, fiscal_quarter: int | None = None
) -> Iterator[Dict[str, Any]]:
    """Yield one matching filing per accession across recent and archived submissions."""
    if form_type not in {"10-K", "10-Q"}:
        raise ValueError("form_type must be either '10-K' or '10-Q'")

    cache_dir = RAW_CACHE_DIR / f"CIK{cik}" / form_type
    cache_dir.mkdir(parents=True, exist_ok=True)
    seen = set()
    failed_downloads = []
    for batch in _filing_batches(fetch_submissions(cik), fiscal_year):
        report_dates = batch.get("reportDate", [])
        for idx, accession in enumerate(batch.get("accessionNumber", [])):
            if batch["form"][idx] != form_type or accession in seen:
                continue

            filing_date = batch["filingDate"][idx]
            if filing_date < f"{fiscal_year - 1}-01-01":
                continue
            report_date = report_dates[idx] if idx < len(report_dates) else None
            # A fiscal year can span calendar years. Use report dates only to bound downloads.
            if report_date and not str(fiscal_year - 1) <= report_date[:4] <= str(fiscal_year + 1):
                continue
            if not re.fullmatch(r"[0-9]{10}-[0-9]{2}-[0-9]{6}", accession):
                logger.warning("Skipping unexpected SEC accession: %s", accession)
                continue

            seen.add(accession)
            primary_doc = batch["primaryDocument"][idx]
            if not primary_doc:
                continue
            archive_url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}"
            url = f"{archive_url}/{quote(primary_doc)}"
            path = cache_dir / f"{accession}{Path(primary_doc).suffix or '.html'}"
            try:
                _cache_filing(path, url)
            except (SECRequestError, requests.RequestException) as exc:
                failed_downloads.append(accession)
                logger.warning("Could not download SEC accession %s: %s", accession, exc)
                continue
            year, period = _read_fiscal_focus(path, archive_url)
            valid_periods = {"FY"} if form_type == "10-K" else {"Q1", "Q2", "Q3"}
            if year is None or period not in valid_periods:
                logger.warning("Skipping %s because its fiscal focus could not be read", accession)
                continue
            quarter = None if period == "FY" else int(period[1])
            if year != fiscal_year or (fiscal_quarter is not None and quarter != fiscal_quarter):
                continue

            yield {
                "accession_number": accession,
                "filing_date": filing_date,
                "report_date": report_date or None,
                "fiscal_year": year,
                "fiscal_quarter": quarter,
                "url": url,
                "file_path": str(path),
            }
    if failed_downloads:
        raise SECRequestError(f"Could not download SEC filings: {', '.join(failed_downloads)}")
