import re
import logging
from typing import List, Dict, Any

logger = logging.getLogger(__name__)

def chunk_text(
    text: str,
    ticker: str,
    form_type: str,
    year: int,
    doc_id: str,
    target_words: int = 400,
    overlap_paragraphs: int = 1
) -> List[Dict[str, Any]]:
    """
    Chunks text into segments of ~400-500 words (approx 500 tokens), 
    respecting paragraph boundaries to keep semantic coherence.
    Tracks page numbers if page markers are present in the text.
    """
    logger.info(f"Chunking text for {ticker} {form_type} {year}...")
    
    # Split text into paragraphs
    paragraphs = text.split("\n\n")
    
    chunks = []
    current_paragraphs = []
    current_word_count = 0
    current_page = 1
    
    chunk_idx = 0
    
    for paragraph in paragraphs:
        paragraph = paragraph.strip()
        if not paragraph:
            continue
            
        # Check if paragraph is a page marker e.g., "--- PAGE 5 ---"
        page_match = re.match(r"^--- PAGE (\d+) ---$", paragraph)
        if page_match:
            current_page = int(page_match.group(1))
            continue # Page marker itself is not added to the text
            
        words = paragraph.split()
        para_word_count = len(words)
        
        # If adding this paragraph exceeds target words and we already have content, yield current chunk
        if current_word_count + para_word_count > target_words and current_paragraphs:
            chunk_text_content = "\n\n".join(current_paragraphs)
            
            chunks.append({
                "id": f"{doc_id}_chunk_{chunk_idx}",
                "doc_id": doc_id,
                "ticker": ticker.upper(),
                "form_type": form_type.upper(),
                "year": year,
                "chunk_index": chunk_idx,
                "page": current_page,
                "text": chunk_text_content
            })
            
            chunk_idx += 1
            
            # Carry over paragraphs for overlap
            overlap_count = min(overlap_paragraphs, len(current_paragraphs))
            if overlap_count > 0:
                current_paragraphs = current_paragraphs[-overlap_count:]
                current_word_count = sum(len(p.split()) for p in current_paragraphs)
            else:
                current_paragraphs = []
                current_word_count = 0
                
        current_paragraphs.append(paragraph)
        current_word_count += para_word_count
        
    # Yield final chunk if there's remaining content
    if current_paragraphs:
        chunk_text_content = "\n\n".join(current_paragraphs)
        chunks.append({
            "id": f"{doc_id}_chunk_{chunk_idx}",
            "doc_id": doc_id,
            "ticker": ticker.upper(),
            "form_type": form_type.upper(),
            "year": year,
            "chunk_index": chunk_idx,
            "page": current_page,
            "text": chunk_text_content
        })
        
    logger.info(f"Generated {len(chunks)} chunks.")
    return chunks
