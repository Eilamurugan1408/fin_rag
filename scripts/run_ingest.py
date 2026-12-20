import argparse
import sys
import os
from time import sleep

# Add parent directory to path so we can import finsight package
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finsight.utils.logger import setup_logging
from finsight.database.connection import init_db
from finsight.ingestion import jobs

def main():
    parser = argparse.ArgumentParser(description="Ingest 10-K, 10-Q filing from SEC EDGAR, or transcript PDF/TXT into FinSight RAG system.")
    parser.add_argument("--ticker", required=True, type=str, help="Stock ticker symbol, e.g. TSLA or AAPL")
    parser.add_argument("--form", default="10-K", choices=["10-K", "10-Q", "TRANSCRIPT"], help="Filing form type or transcript")
    parser.add_argument("--fiscal-year", "--year", required=True, type=int, help="Fiscal year of the filing/transcript")
    parser.add_argument("--fiscal-quarter", "--quarter", type=int, choices=[1, 2, 3, 4], help="Optional fiscal quarter")
    parser.add_argument("--file", type=str, help="Path to local transcript file (required if --form is TRANSCRIPT)")
    
    args = parser.parse_args()
    
    setup_logging()
    init_db()
    
    ticker = args.ticker.upper().strip()
    form = args.form.upper().strip()
    year = args.fiscal_year
    quarter = args.fiscal_quarter
    if quarter is not None and (form == "10-K" or (form == "10-Q" and quarter == 4)):
        parser.error("A 10-K covers the fiscal year. A 10-Q can be filtered to Q1, Q2, or Q3.")
    
    print(f"==================================================")
    print(f"Starting ingestion for {ticker} {form} FY{year}...")
    if args.file:
        print(f"File: {args.file}")
    print(f"==================================================")
    
    try:
        upload = {}
        if form == "TRANSCRIPT":
            if not args.file:
                print("\nERROR: --file argument is required when --form is TRANSCRIPT.", file=sys.stderr)
                sys.exit(1)
            if not os.path.exists(args.file):
                print(f"\nERROR: File not found at {args.file}", file=sys.stderr)
                sys.exit(1)
                
            file_name = os.path.basename(args.file)
            with open(args.file, "rb") as f:
                file_content = f.read()
                
            upload = {"file_name": file_name, "file_content": file_content}

        job_id = jobs.submit_job(ticker, form, year, quarter, **upload)
        print(f"Ingestion job {job_id}", flush=True)
        while True:
            job = jobs.get_job(job_id)
            if job["status"] == "succeeded":
                doc_ids = job["document_ids"]
                print(f"\nIndexed {len(doc_ids)} document(s): {', '.join(doc_ids)}")
                break
            if job["status"] == "failed":
                raise RuntimeError(job["last_error"])
            if not jobs.process_next_job():
                sleep(jobs.IDLE_SECONDS)
    except Exception as e:
        print(f"\nERROR: Ingestion failed: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()

