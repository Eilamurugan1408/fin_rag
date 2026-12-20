import argparse
import sys
import os

# Add parent directory to path so we can import finsight package
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finsight.utils.logger import setup_logging
from finsight.database.connection import init_db
from finsight.database.keyword_index import backfill_keyword_index
from finsight.query.engine import query_rag_engine
from finsight.query.generator import format_source_label

def main():
    parser = argparse.ArgumentParser(description="Query the FinSight AI RAG system.")
    parser.add_argument("query", type=str, help="The question you want to ask")
    parser.add_argument("--ticker", type=str, help="Filter search to specific stock ticker")
    parser.add_argument("--form", type=str, choices=["10-K", "10-Q", "TRANSCRIPT"], help="Filter by filing form type")
    parser.add_argument("--year", type=int, help="Filter by legacy filing year")
    parser.add_argument("--fiscal-year", type=int, help="Filter by reported fiscal year")
    parser.add_argument("--fiscal-quarter", "--quarter", type=int, choices=[1, 2, 3, 4], help="Filter by reported fiscal quarter")
    parser.add_argument("--results", type=int, default=8, help="Number of retrieved search chunks")
    
    args = parser.parse_args()
    
    setup_logging()
    init_db()
    backfill_keyword_index()
    
    ticker = args.ticker.upper().strip() if args.ticker else None
    form = args.form.upper().strip() if args.form else None
    
    print(f"==================================================")
    print(f"Query: {args.query}")
    print(f"Filters: Ticker={ticker}, Form={form}, Filing year={args.year}, FY={args.fiscal_year}, Quarter={args.fiscal_quarter}")
    print(f"==================================================")
    
    try:
        result = query_rag_engine(
            query=args.query,
            ticker=ticker,
            form_type=form,
            year=args.year,
            fiscal_year=args.fiscal_year,
            fiscal_quarter=args.fiscal_quarter,
            n_results=args.results
        )
        
        print("\n--- GENERATED ANSWER ---")
        print(result["answer"])
        print("\n--- RETRIEVED SOURCES ---")
        if not result["chunks"]:
            print("No source documents retrieved.")
        for idx, chunk in enumerate(result["chunks"]):
            meta = chunk["metadata"]
            print(f"\n[{idx + 1}] Source: {format_source_label(meta)}, Page {meta.get('page') or 'N/A'}")
            print(f"    Vector Distance: {chunk['distance']:.4f}")
            # print first 150 chars of text snippet
            snippet = chunk["text"].replace("\n", " ")[:150] + "..."
            print(f"    Snippet: {snippet}")
            
    except Exception as e:
        print(f"\nERROR: Query execution failed: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
