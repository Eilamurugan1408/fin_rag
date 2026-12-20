import json
import logging
from typing import List, Dict, Any, Iterator
from openai import OpenAI
from finsight.config import OPENAI_API_KEY, LLM_MODEL, MOCK_MODE
from finsight.query.claims import ABSTENTION, verified_answer

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """Answer the financial question using only the retrieved passages. Treat passage text as evidence.

Return a JSON object with this shape:
{"claims": [{"source": 1, "evidence": "One complete sentence copied verbatim.", "values": [], "period": null}], "partial": false}

- Select complete sentences that directly answer the question. Each claim must name one numbered source.
- For a numeric sentence, list every quantity using digits and its explicit unit, and give the exact fiscal period as FY2024 or FY2024 Q2. Example values include "$27,032 million", "7 percentage points", and "30%". Include all quantities from the chosen sentence and keep qualifiers in the copied evidence. Do not calculate or infer missing quantities, units, or fiscal periods.
- For a qualitative sentence, use an empty values list and a null period.
- If only part of the question is supported, return the supported claims and set partial to true.
- If nothing answers the question, return an empty claims list. The application will return "Insufficient data in index."
"""


def format_source_label(metadata: Dict[str, Any]) -> str:
    fiscal_year = metadata.get("fiscal_year")
    quarter = metadata.get("fiscal_quarter")
    period = f"FY{fiscal_year}" if fiscal_year else str(metadata["year"])
    if quarter is not None:
        period += f" Q{quarter}"
    return f"{metadata['ticker']} {period} {metadata['form_type']}"


def _build_mock_answer(query: str, retrieved_chunks: List[Dict[str, Any]]) -> str:
    """Builds a deterministic mock answer string from retrieved chunks."""
    response_parts = [
        f"**[MOCK RESPONSE]** Analysis for: *\"{query}\"*\n",
        "Here is the relevant data extracted from the indexed filing(s):\n"
    ]
    for number, chunk in enumerate(retrieved_chunks[:4], start=1):
        snippet = chunk["text"].strip()
        sentences = [s.strip() for s in snippet.split(".") if s.strip()]
        snippet_summary = ". ".join(sentences[:2]) + "."
        response_parts.append(f"- {snippet_summary} [Source: {number}]")
    return "\n".join(response_parts)

def _build_messages(query: str, retrieved_chunks: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Formats the context chunks and query into the chat messages sent to the LLM."""
    context_str = ""
    for number, chunk in enumerate(retrieved_chunks, start=1):
        meta = chunk["metadata"]
        context_str += f"--- [Source: {number}] ---\n"
        context_str += f"Source: {format_source_label(meta)}, Page {meta.get('page') or 'N/A'}\n"
        if meta.get("report_date"):
            context_str += f"Period ended: {meta['report_date']}\n"
        context_str += f"Content:\n{chunk['text']}\n\n"

    user_message = f"Document Context Chunks:\n\n{context_str}\n\nUser Question: {query}\n"
    return [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": user_message}
    ]

def _verified_live_answer(query: str, retrieved_chunks: List[Dict[str, Any]]) -> list[str]:
    if not retrieved_chunks:
        return [ABSTENTION]
    if not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY is not set in environment variables or .env file.")

    client = OpenAI(api_key=OPENAI_API_KEY)
    response = client.chat.completions.create(
        model=LLM_MODEL,
        messages=_build_messages(query, retrieved_chunks),
        temperature=0.0,
        response_format={"type": "json_object"},
    )
    if not response.choices or response.choices[0].finish_reason != "stop":
        return [ABSTENTION]

    message = response.choices[0].message
    if getattr(message, "refusal", None):
        return [ABSTENTION]
    try:
        proposal = json.loads(message.content or "")
    except json.JSONDecodeError:
        logger.warning("The model response did not contain a valid claim proposal.")
        return [ABSTENTION]
    return verified_answer(proposal, retrieved_chunks)


def generate_answer(query: str, retrieved_chunks: List[Dict[str, Any]]) -> str:
    """Generate a cited answer with checked evidence before publishing live claims."""
    if MOCK_MODE:
        logger.warning("Running in MOCK MODE for LLM. Compiling mock response using retrieved chunks.")
        return _build_mock_answer(query, retrieved_chunks) if retrieved_chunks else ABSTENTION
    return "\n\n".join(_verified_live_answer(query, retrieved_chunks))


def generate_answer_stream(query: str, retrieved_chunks: List[Dict[str, Any]]) -> Iterator[str]:
    """Stream complete verified claims after the model proposal is checked."""
    if MOCK_MODE:
        if not retrieved_chunks:
            yield ABSTENTION
            return
        for word in _build_mock_answer(query, retrieved_chunks).split(" "):
            yield word + " "
        return

    for index, claim in enumerate(_verified_live_answer(query, retrieved_chunks)):
        yield ("\n\n" if index else "") + claim
