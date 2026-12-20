import json
import subprocess
import sys
from pathlib import Path

from finsight.evaluation import score_case, summarize


def _chunk(chunk_id, doc_id, text):
    return {"id": chunk_id, "metadata": {"doc_id": doc_id}, "text": text}


def test_score_distinguishes_right_evidence_from_resolvable_citations():
    passage = "Revenue was $27,032 million."
    case = {
        "id": "operating-result",
        "question": "What was the result?",
        "answer": "$27,032 million",
        "answer_terms": [["27,032 million", "27.032 billion"]],
        "evidence": [{"document": "filing", "passage": passage}],
    }
    response = {
        "answer": "It was $27.032 billion. [Source: 1] [Source: 2] [Source: 9] [Source:]",
        "chunks": [
            _chunk("wrong", "different-period", passage),
            _chunk("broken", "filing-id", passage),
            _chunk("right", "filing-id", passage),
        ],
    }
    doc_ids = {"filing": "filing-id"}
    scored = score_case(case, response, doc_ids, 1, lambda chunk: chunk["id"] != "broken")
    assert scored["answer_match"]
    assert scored["evidence"][0]["rank"] is None
    assert not scored["evidence"][0]["cited"]
    assert [item["resolved"] for item in scored["citations"]] == [True, False, False, False]

    correct = {**response, "answer": "It was $27,032 million. [Source: 3]"}
    scored = score_case(case, correct, doc_ids, 3, lambda chunk: True)
    assert scored["evidence"][0]["rank"] == 2
    assert scored["evidence"][0]["cited"]
    assert scored["citations"][0]["chunk_id"] == "right"

    near_miss = {**response, "answer": "It was $127,032 million. [Source: 3]"}
    assert not score_case(case, near_miss, doc_ids, 3, lambda chunk: True)["answer_match"]


def test_abstention_requires_the_refusal_even_when_context_was_retrieved():
    case = {"id": "absent-metric", "question": "What was the margin?", "answer": None, "evidence": []}
    chunk = _chunk("c1", "nearby", "Revenue was $27,032 million.")
    no_context = score_case(case, {"answer": "Insufficient data in index.", "chunks": []}, {}, 2, lambda _: True)
    answered_anyway = score_case(case, {
        "answer": "Insufficient data in index. The margin was 12%. [Source: 1]", "chunks": [chunk],
    }, {}, 2, lambda _: True)

    metrics = summarize([no_context, answered_anyway])
    assert metrics["abstention"] == {"passed": 1, "total": 2, "rate": 0.5}
    assert metrics["abstention_with_context"] == {"passed": 0, "total": 1, "rate": 0.0}
    assert metrics["citation_resolution"]["passed"] == 1


def test_offline_evaluation_runs_the_fixture_corpus_through_the_api():
    root = Path(__file__).resolve().parents[1]
    run = subprocess.run(
        [sys.executable, str(root / "scripts" / "run_rag_eval.py"), "--mode", "mock", "--json"],
        cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60,
    )
    assert run.returncode == 0, run.stderr
    report = json.loads(run.stdout)
    assert report["mode"] == "mock"
    assert len(report["documents"]) == 4

    metrics = report["metrics"]
    assert metrics["evidence_recall"]["passed"] == metrics["evidence_recall"]["total"] == 7
    assert metrics["citation_resolution"]["passed"] == metrics["citation_resolution"]["total"] > 0
    assert metrics["abstention"]["total"] == 3
    assert metrics["abstention_with_context"]["total"] == 2
    by_id = {case["id"]: case for case in report["cases"]}
    assert by_id["q2-operating-income"]["evidence"][0]["cited"]
    assert by_id["unsupported-year"]["abstained"]
