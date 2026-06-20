import argparse
import sys
import os

# Add parent directory to path so we can import finsight package
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finsight.utils.logger import setup_logging
from finsight.database.connection import init_db
from finsight.ingestion.pipeline import ingest_ticker_filing, ingest_transcript_file

def main():
    parser = argparse.ArgumentParser(description="Ingest 10-K, 10-Q filing from SEC EDGAR, or transcript PDF/TXT into FinSight RAG system.")
    parser.add_argument("--ticker", required=True, type=str, help="Stock ticker symbol, e.g. TSLA or AAPL")
    parser.add_argument("--form", default="10-K", choices=["10-K", "10-Q", "TRANSCRIPT"], help="Filing form type or transcript")
    parser.add_argument("--year", required=True, type=int, help="Year of the filing/transcript")
    parser.add_argument("--file", type=str, help="Path to local transcript file (required if --form is TRANSCRIPT)")
    
    args = parser.parse_args()
    
    setup_logging()
    init_db()
    
    ticker = args.ticker.upper().strip()
    form = args.form.upper().strip()
    year = args.year
    
    print(f"==================================================")
    print(f"Starting Ingestion for {ticker} {form} {year}...")
    if args.file:
        print(f"File: {args.file}")
    print(f"==================================================")
    
    try:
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
                
            doc_id = ingest_transcript_file(
                ticker=ticker,
                year=year,
                quarter=None,
                file_name=file_name,
                file_content=file_content
            )
        else:
            doc_id = ingest_ticker_filing(ticker=ticker, form_type=form, year=year)
            
        print(f"\nSUCCESS: Document ingested successfully. ID: {doc_id}")
    except Exception as e:
        print(f"\nERROR: Ingestion failed: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()

