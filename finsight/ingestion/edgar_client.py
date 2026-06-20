import os
import time
import requests
import json
import logging
from pathlib import Path
from typing import Optional, Dict, Any, List
from finsight.config import SEC_USER_AGENT, RAW_CACHE_DIR

logger = logging.getLogger(__name__)

# SEC rate limit: max 10 requests per second. We will enforce 0.2 seconds sleep between requests (5 req/sec).
LAST_REQ_TIME = 0.0
RATE_LIMIT_SLEEP = 0.2

def _sec_request(url: str) -> requests.Response:
    """Make an HTTP GET request to the SEC EDGAR system with proper headers and rate limiting."""
    global LAST_REQ_TIME
    
    # Enforce rate limit
    elapsed = time.time() - LAST_REQ_TIME
    if elapsed < RATE_LIMIT_SLEEP:
        time.sleep(RATE_LIMIT_SLEEP - elapsed)
        
    headers = {
        "User-Agent": SEC_USER_AGENT,
        "Accept-Encoding": "gzip, deflate"
    }
    
    logger.info(f"Fetching SEC URL: {url}")
    response = requests.get(url, headers=headers)
    LAST_REQ_TIME = time.time()
    
    if response.status_code != 200:
        logger.error(f"SEC request failed. Status: {response.status_code}, Body: {response.text[:200]}")
        response.raise_for_status()
        
    return response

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

def download_filing(ticker: str, form_type: str, year: int) -> Dict[str, Any]:
    """
    Downloads a 10-K or 10-Q filing for a ticker and year.
    Returns metadata dict containing: local file_path, URL, accession number, filing_date.
    Uses local cache to avoid re-downloading.
    """
    ticker = ticker.upper()
    form_type = form_type.upper()
    if form_type not in ["10-K", "10-Q"]:
        raise ValueError("form_type must be either '10-K' or '10-Q'")
        
    # Check cache first
    cache_subdir = RAW_CACHE_DIR / ticker / form_type
    cache_subdir.mkdir(parents=True, exist_ok=True)
    
    # We will search cache for matching year first
    cached_metadata_file = cache_subdir / f"metadata_{year}.json"
    if cached_metadata_file.exists():
        try:
            with open(cached_metadata_file, "r") as f:
                meta = json.load(f)
                local_path = Path(meta["file_path"])
                if local_path.exists():
                    logger.info(f"Filing found in local cache: {local_path}")
                    return meta
        except Exception as e:
            logger.warning(f"Error reading metadata cache for {ticker} {form_type} {year}: {e}")
            
    # Fetch from SEC EDGAR
    cik = get_cik_for_ticker(ticker)
    submissions = fetch_submissions(cik)
    
    recent_filings = submissions.get("filings", {}).get("recent", {})
    if not recent_filings:
        raise ValueError(f"No recent filings found for CIK {cik}")
        
    # Find matching filing
    num_filings = len(recent_filings.get("accessionNumber", []))
    target_idx = None
    
    for i in range(num_filings):
        f_type = recent_filings["form"][i]
        f_date = recent_filings["filingDate"][i]  # YYYY-MM-DD
        f_year = int(f_date.split("-")[0])
        
        # We match based on the year of filing
        if f_type == form_type and f_year == year:
            target_idx = i
            break
            
    if target_idx is None:
        raise FileNotFoundError(f"Could not find a {form_type} filing for {ticker} in the year {year}.")
        
    accession_number = recent_filings["accessionNumber"][target_idx]
    primary_doc = recent_filings["primaryDocument"][target_idx]
    filing_date = recent_filings["filingDate"][target_idx]
    
    # Accession number without hyphens is used in archive paths
    acc_no_hyphens = accession_number.replace("-", "")
    
    url = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc_no_hyphens}/{primary_doc}"
    
    # Download raw document content
    resp = _sec_request(url)
    content = resp.text
    
    # Write raw content to file
    file_ext = Path(primary_doc).suffix or ".html"
    local_file_name = f"{ticker}_{form_type}_{year}{file_ext}"
    local_file_path = cache_subdir / local_file_name
    
    with open(local_file_path, "w", encoding="utf-8") as f:
        f.write(content)
        
    metadata = {
        "id": f"{ticker}_{form_type}_{year}_{accession_number}",
        "ticker": ticker,
        "form_type": form_type,
        "filing_date": filing_date,
        "accession_number": accession_number,
        "url": url,
        "file_path": str(local_file_path),
        "status": "PENDING"
    }
    
    # Save metadata cache
    with open(cached_metadata_file, "w") as f:
        json.dump(metadata, f)
        
    return metadata
