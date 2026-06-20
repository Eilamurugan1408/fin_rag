import logging
from typing import List, Dict, Any
from openai import OpenAI
from finsight.config import OPENAI_API_KEY, LLM_MODEL, MOCK_MODE

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are FinSight AI, a senior financial intelligence assistant. Your task is to answer the user's query using ONLY the provided document context chunks.

Follow these strict rules:
1. Base your answer entirely on the provided context chunks. Do not use any outside knowledge.
2. If the context does not contain enough information to answer the question, respond with exactly: "Insufficient data in index." Do not attempt to guess or extrapolate.
3. For every claim, fact, or metric you state, you MUST insert an inline citation immediately following the sentence/claim. 
   - Format citations exactly as: [Source: {ticker} {year} {form_type}, p. {page}]
   - If the page number is not available or is 0, omit page or use "N/A" (e.g., [Source: AAPL 2024 10-K, p. N/A]).
4. Be precise, detailed, and format numbers cleanly. Use markdown tables or lists when presenting financial figures.
"""

def generate_answer(query: str, retrieved_chunks: List[Dict[str, Any]]) -> str:
    """
    Constructs the prompt with query and retrieved context, 
    calls the OpenAI Chat Completion API, and returns the grounded answer with citations.
    """
    if MOCK_MODE:
        logger.warning("Running in MOCK MODE for LLM. Compiling mock response using retrieved chunks.")
        if not retrieved_chunks:
            return "Insufficient data in index."
        
        # Build a structured response listing snippets and proper citations
        response_parts = [
            f"**[MOCK RESPONSE]** Analysis for: *\"{query}\"*\n",
            "Here is the relevant data extracted from the indexed filing(s):\n"
        ]
        for idx, chunk in enumerate(retrieved_chunks[:4]):
            meta = chunk["metadata"]
            snippet = chunk["text"].strip()
            # truncate snippet to first 3 sentences
            sentences = [s.strip() for s in snippet.split(".") if s.strip()]
            snippet_summary = ". ".join(sentences[:2]) + "."
            response_parts.append(
                f"- {snippet_summary} [Source: {meta['ticker']} {meta['year']} {meta['form_type']}, p. {meta.get('page', 'N/A')}]"
            )
        return "\n".join(response_parts)

    if not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY is not set in environment variables or .env file.")
        
    if not retrieved_chunks:
        return "Insufficient data in index."
        
    client = OpenAI(api_key=OPENAI_API_KEY)
    
    # Format the context chunks for the prompt
    context_str = ""
    for idx, chunk in enumerate(retrieved_chunks):
        meta = chunk["metadata"]
        context_str += f"--- CONTEXT CHUNK {idx + 1} ---\n"
        context_str += f"Source: {meta['ticker']} {meta['year']} {meta['form_type']}, Page {meta.get('page', 'N/A')}\n"
        context_str += f"Content:\n{chunk['text']}\n\n"
        
    user_message = f"Document Context Chunks:\n\n{context_str}\n\nUser Question: {query}\n"
    
    logger.info("Calling OpenAI Chat Completion API...")
    try:
        response = client.chat.completions.create(
            model=LLM_MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_message}
            ],
            temperature=0.0 # Force deterministic grounded responses
        )
        answer = response.choices[0].message.content
        return answer.strip()
    except Exception as e:
        logger.error(f"Error generating answer from OpenAI API: {e}")
        raise e
