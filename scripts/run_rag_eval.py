import argparse
import json
import logging
import os
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory, gettempdir
from unittest.mock import patch
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from finsight.evaluation import score_case, summarize


def _index_corpus(dataset: dict, dataset_dir: Path) -> dict[str, str]:
    from finsight.database import connection, models
    from finsight.ingestion import pipeline

    companies = {company["ticker"]: company for company in dataset["companies"]}
    with closing(connection.get_db_connection()) as conn:
        for company in companies.values():
            models.add_company(conn, **company)

    def fixture_filings(cik, form_type, fiscal_year, fiscal_quarter):
        for document in dataset["documents"]:
            quarter = document.get("fiscal_quarter")
            if (
                companies[document["ticker"]]["cik"] == cik
                and document["form_type"] == form_type
                and document["fiscal_year"] == fiscal_year
                and (fiscal_quarter is None or quarter == fiscal_quarter)
            ):
                yield {
                    "accession_number": document["accession_number"],
                    "filing_date": document["filing_date"],
                    "report_date": document["report_date"],
                    "fiscal_year": fiscal_year,
                    "fiscal_quarter": quarter,
                    "url": document["source_url"],
                    "file_path": str(dataset_dir / document["file"]),
                }

    document_ids = {}
    with patch.object(pipeline, "download_filings", fixture_filings):
        for document in dataset["documents"]:
            ticker, form = document["ticker"], document["form_type"]
            year, quarter = document["fiscal_year"], document.get("fiscal_quarter")
            if form == "TRANSCRIPT":
                file = dataset_dir / document["file"]
                doc_id = pipeline.ingest_transcript_file(ticker, year, quarter, file.name, file.read_bytes())
            else:
                doc_id = document["accession_number"]
                indexed = pipeline.ingest_ticker_filings(ticker, form, year, quarter)
                if doc_id not in indexed:
                    raise ValueError(f"Evaluation filing {doc_id} was not indexed.")
            document_ids[document["id"]] = doc_id
    return document_ids


def _run(dataset_path: Path, mode: str, top_k: int, workspace: Path) -> dict:
    dataset = json.loads(dataset_path.read_text(encoding="utf-8"))
    # Configure persistence before importing the API or ingestion modules.
    os.environ.update({
        "SQLITE_DB_PATH": str(workspace / "catalog.db"),
        "CHROMA_DB_PATH": str(workspace / "chroma"),
        "RAW_CACHE_DIR": str(workspace / "raw"),
        "MOCK_MODE": "true" if mode == "mock" else "false",
    })

    import chromadb
    from fastapi.testclient import TestClient
    from finsight.api.main import app
    from finsight.config import EMBEDDING_MODEL, LLM_MODEL, OPENAI_API_KEY
    from finsight.vector_db import client as vector_db

    logging.basicConfig(level=logging.WARNING, stream=sys.stderr, force=True)
    if mode == "live" and not OPENAI_API_KEY:
        raise ValueError("Live evaluation requires OPENAI_API_KEY.")

    results = []
    with patch.object(vector_db, "_chroma_client", chromadb.EphemeralClient()), TestClient(app) as client:
        document_ids = _index_corpus(dataset, dataset_path.parent)

        def resolves(chunk):
            url = chunk.get("source_url", "")
            target = urlsplit(url)
            if target.scheme or target.netloc or target.path != "/api/v1/sources":
                return False
            response = client.get(url)
            _, separator, passage = response.text.partition("\n\n")
            return response.status_code == 200 and bool(separator) and passage == chunk["text"]

        for case in dataset["cases"]:
            response = client.post("/api/v1/query", json={
                **case["filters"], "query": case["question"], "n_results": top_k,
            })
            if response.status_code != 200:
                raise RuntimeError(f"Query failed for {case['id']} (HTTP {response.status_code}): {response.text}")
            results.append(score_case(case, response.json(), document_ids, top_k, resolves))

    return {
        "dataset": dataset["name"],
        "mode": mode,
        "top_k": top_k,
        "answer_model": "mock" if mode == "mock" else LLM_MODEL,
        "embedding_model": "mock" if mode == "mock" else EMBEDDING_MODEL,
        "documents": [{"id": doc["id"], "source_url": doc["source_url"]} for doc in dataset["documents"]],
        "metrics": summarize(results),
        "cases": results,
    }


def _print_summary(report: dict) -> None:
    print(f"{report['dataset']} | {report['mode']} mode | top {report['top_k']} passages")
    labels = {
        "evidence_recall": f"Evidence recall@{report['top_k']}",
        "answer_match": "Known-answer match",
        "citation_resolution": "Citation links resolved",
        "cited_evidence": "Required passages cited",
        "abstention": "Unsupported questions abstained",
        "abstention_with_context": "Unsupported questions abstained with retrieved context",
    }
    for key, metric in report["metrics"].items():
        percentage = f" ({metric['rate']:.0%})" if metric["rate"] is not None else " (n/a)"
        print(f"{labels[key]}  {metric['passed']}/{metric['total']}{percentage}")
    print()
    for case in report["cases"]:
        if case["expected_answer"] is None:
            detail = "abstained" if case["abstained"] else "answered unsupported question"
            print(f"{case['id']}  {detail} | {len(case['retrieved_chunks'])} retrieved")
        else:
            evidence = case["evidence"]
            retrieved = sum(item["rank"] is not None for item in evidence)
            cited = sum(item["cited"] for item in evidence)
            answer = "matched known answer" if case["answer_match"] else "missed known answer"
            print(f"{case['id']}  evidence {retrieved}/{len(evidence)} | cited {cited}/{len(evidence)} | {answer}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate evidence retrieval, citations, and abstention.")
    parser.add_argument("--dataset", type=Path, default=ROOT / "evals" / "msft-fy24.json")
    parser.add_argument("--mode", choices=("mock", "live"), default="mock")
    parser.add_argument("--top-k", type=int, default=2)
    parser.add_argument("--json", action="store_true", help="Print a machine-readable report with per-case details.")
    parser.add_argument("--strict", action="store_true", help="Exit with status 1 if a scored check misses.")
    args = parser.parse_args()
    if args.top_k < 1:
        parser.error("--top-k must be positive.")

    temp_root = Path(gettempdir()).resolve()
    if os.name == "nt" and not str(temp_root).startswith("\\\\?\\"):
        temp_root = Path("//?/" + temp_root.as_posix())
    try:
        with TemporaryDirectory(prefix="r-", dir=temp_root) as directory:
            report = _run(args.dataset.resolve(), args.mode, args.top_k, Path(directory))
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"Evaluation failed: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        _print_summary(report)
    if args.strict and any(
        metric["passed"] < metric["total"] for metric in report["metrics"].values()
    ):
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
