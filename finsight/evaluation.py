import re
from collections.abc import Callable
from unicodedata import normalize

ABSTENTION = "Insufficient data in index."
CITATION = re.compile(r"\[Source:([^\]\r\n]*)\]", re.IGNORECASE)


def _normalized(text: str) -> str:
    text = normalize("NFKC", text).casefold()
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    return " ".join(text.split())


def _matches_answer(answer: str, answer_terms: list[list[str]]) -> bool:
    text = _normalized(CITATION.sub("", answer))
    return all(
        any(re.search(rf"(?<!\w)(?<!\d\.){re.escape(_normalized(term))}(?!\w|\.\d)", text) for term in variants)
        for variants in answer_terms
    )


def score_case(
    case: dict, response: dict, document_ids: dict[str, str], top_k: int, resolves: Callable[[dict], bool],
) -> dict:
    answer, chunks = response["answer"], response["chunks"]
    citations = []
    resolved_references = {}
    resolved_chunk_ids = set()
    for match in CITATION.finditer(answer):
        reference = match.group(1).strip()
        chunk = None
        if re.fullmatch(r"[1-9][0-9]{0,8}", reference) and int(reference) <= len(chunks):
            chunk = chunks[int(reference) - 1]
        if chunk is not None and reference not in resolved_references:
            resolved_references[reference] = resolves(chunk)
        resolved = resolved_references.get(reference, False)
        if resolved:
            resolved_chunk_ids.add(chunk["id"])
        citations.append({
            "reference": reference,
            "chunk_id": chunk["id"] if chunk else None,
            "resolved": resolved,
        })

    evidence = []
    for item in case["evidence"]:
        expected_doc = document_ids[item["document"]]
        excerpt = _normalized(item["passage"])
        matches = [
            (rank, chunk["id"])
            for rank, chunk in enumerate(chunks, start=1)
            if chunk["metadata"]["doc_id"] == expected_doc and excerpt in _normalized(chunk["text"])
        ]
        evidence.append({
            **item,
            "rank": next((rank for rank, _ in matches if rank <= top_k), None),
            "cited": any(chunk_id in resolved_chunk_ids for _, chunk_id in matches),
        })

    expected = case["answer"]
    return {
        "id": case["id"],
        "question": case["question"],
        "expected_answer": expected,
        "answer": answer,
        "answer_match": _matches_answer(answer, case["answer_terms"]) if expected is not None else None,
        "abstained": answer.strip() == ABSTENTION,
        "retrieved_chunks": [chunk["id"] for chunk in chunks],
        "evidence": evidence,
        "citations": citations,
    }


def summarize(results: list[dict]) -> dict:
    def tally(checks):
        counts = list(checks)
        passed, total = sum(counts), len(counts)
        return {"passed": passed, "total": total, "rate": passed / total if total else None}

    supported = [case for case in results if case["expected_answer"] is not None]
    unsupported = [case for case in results if case["expected_answer"] is None]
    return {
        "evidence_recall": tally(item["rank"] is not None for case in supported for item in case["evidence"]),
        "answer_match": tally(case["answer_match"] for case in supported),
        "citation_resolution": tally(item["resolved"] for case in results for item in case["citations"]),
        "cited_evidence": tally(item["cited"] for case in supported for item in case["evidence"]),
        "abstention": tally(case["abstained"] for case in unsupported),
        "abstention_with_context": tally(case["abstained"] for case in unsupported if case["retrieved_chunks"]),
    }
