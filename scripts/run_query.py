import argparse
import sys
import os

# Add parent directory to path so we can import finsight package
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from finsight.utils.logger import setup_logging
from finsight.database.connection import init_db
from finsight.query.engine import query_rag_engine

def main():
    parser = argparse.ArgumentParser(description="Query the FinSight AI RAG system.")
    parser.add_argument("query", type=str, help="The question you want to ask")
    parser.add_argument("--ticker", type=str, help="Filter search to specific stock ticker")
    parser.add_argument("--form", type=str, choices=["10-K", "10-Q", "TRANSCRIPT"], help="Filter by filing form type")
    parser.add_argument("--year", type=int, help="Filter by filing year")
    parser.add_argument("--results", type=int, default=8, help="Number of retrieved search chunks")
    
    args = parser.parse_args()
    
    setup_logging()
    init_db()
    
    ticker = args.ticker.upper().strip() if args.ticker else None
    form = args.form.upper().strip() if args.form else None
    
    print(f"==================================================")
    print(f"Query: {args.query}")
    print(f"Filters: Ticker={ticker}, Form={form}, Year={args.year}")
    print(f"==================================================")
    
    try:
        result = query_rag_engine(
            query=args.query,
            ticker=ticker,
            form_type=form,
            year=args.year,
            n_results=args.results
        )
        
        print("\n--- GENERATED ANSWER ---")
        print(result["answer"])
        print("\n--- RETRIEVED SOURCES ---")
        if not result["chunks"]:
            print("No source documents retrieved.")
        for idx, chunk in enumerate(result["chunks"]):
            meta = chunk["metadata"]
            print(f"\n[{idx + 1}] Source: {meta['ticker']} {meta['year']} {meta['form_type']}, Page {meta.get('page', 'N/A')}")
            print(f"    Vector Distance: {chunk['distance']:.4f}")
            # print first 150 chars of text snippet
            snippet = chunk["text"].replace("\n", " ")[:150] + "..."
            print(f"    Snippet: {snippet}")
            
    except Exception as e:
        print(f"\nERROR: Query execution failed: {e}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
