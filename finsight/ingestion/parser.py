import os
import re
import logging
from pathlib import Path

import pdfplumber
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

def parse_html_filing(file_path: Path) -> str:
    """Parses raw HTML SEC filing and extracts clean text."""
    logger.info(f"Parsing HTML filing: {file_path}")
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            html_content = f.read()
            
        soup = BeautifulSoup(html_content, "html.parser")
        
        # Remove script and style elements
        for element in soup(["script", "style", "noscript", "head", "title"]):
            element.decompose()
            
        # Get text, separating block elements by double newlines to preserve boundaries
        text = soup.get_text(separator="\n\n")
        
        # Clean text
        cleaned_text = clean_extracted_text(text)
        return cleaned_text
    except Exception as e:
        logger.error(f"Error parsing HTML filing {file_path}: {e}")
        raise e

def parse_pdf_filing(file_path: Path) -> str:
    """Parses PDF document using pdfplumber and extracts text."""
    logger.info(f"Parsing PDF filing: {file_path}")
    try:
        text_parts = []
        with pdfplumber.open(file_path) as pdf:
            for page_num, page in enumerate(pdf.pages, start=1):
                page_text = page.extract_text()
                if page_text:
                    # Append a page indicator to track pages during chunking/citation
                    text_parts.append(f"\n--- PAGE {page_num} ---\n")
                    text_parts.append(page_text)
                    
        full_text = "\n".join(text_parts)
        return clean_extracted_text(full_text)
    except Exception as e:
        logger.error(f"Error parsing PDF filing {file_path}: {e}")
        raise e

def clean_extracted_text(text: str) -> str:
    """Normalizes whitespace and removes noise from parsed text, preserving paragraph boundaries."""
    # Standardize newlines
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    
    # Replace multiple spaces/tabs with a single space
    text = re.sub(r"[ \t]+", " ", text)
    
    # Normalize paragraphs (double newlines)
    text = re.sub(r"\n{3,}", "\n\n", text)
    
    # Split by double newlines, clean individual paragraphs, then rejoin
    paragraphs = text.split("\n\n")
    cleaned_paragraphs = []
    
    for p in paragraphs:
        # Strip each line inside the paragraph and join with a space to merge hard word wraps
        p_lines = [line.strip() for line in p.split("\n") if line.strip()]
        if p_lines:
            cleaned_p = " ".join(p_lines)
            cleaned_paragraphs.append(cleaned_p)
            
    return "\n\n".join(cleaned_paragraphs)

def parse_document(file_path_str: str) -> str:
    """Automatically detects file type and parses it."""
    file_path = Path(file_path_str)
    if not file_path.exists():
        raise FileNotFoundError(f"File not found at {file_path_str}")
        
    ext = file_path.suffix.lower()
    if ext in [".html", ".htm"]:
        return parse_html_filing(file_path)
    elif ext == ".pdf":
        return parse_pdf_filing(file_path)
    elif ext in [".txt", ".text"]:
        # Fallback simple text read
        with open(file_path, "r", encoding="utf-8") as f:
            return clean_extracted_text(f.read())
    else:
        logger.warning(f"Unknown extension {ext}. Attempting to parse as plain text.")
        with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
            return clean_extracted_text(f.read())
