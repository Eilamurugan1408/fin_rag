import logging
from typing import List
from openai import OpenAI
import hashlib
from finsight.config import OPENAI_API_KEY, EMBEDDING_MODEL, MOCK_MODE

logger = logging.getLogger(__name__)

def get_embeddings(texts: List[str], batch_size: int = 100) -> List[List[float]]:
    """
    Generates vector embeddings for a list of texts using OpenAI API.
    Handles batching to optimize request limits.
    """
    if MOCK_MODE:
        logger.warning("Running in MOCK MODE for embeddings. Generating mock deterministic vectors.")
        mock_embeddings = []
        for text in texts:
            # Create a deterministic 1536-dimension float list based on the text hash
            h = hashlib.sha256(text.encode("utf-8")).digest()
            vector = []
            for j in range(1536):
                byte_val = h[(j * 7) % len(h)]
                vector.append(float(byte_val) / 255.0 - 0.5)
            mock_embeddings.append(vector)
        return mock_embeddings

    if not OPENAI_API_KEY:
        raise ValueError("OPENAI_API_KEY is not set in environment variables or .env file.")
        
    client = OpenAI(api_key=OPENAI_API_KEY)
    embeddings = []
    
    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        logger.info(f"Generating embeddings for batch {i // batch_size + 1} ({len(batch)} items)...")
        try:
            response = client.embeddings.create(
                input=batch,
                model=EMBEDDING_MODEL
            )
            batch_embeddings = [emb.embedding for emb in response.data]
            embeddings.extend(batch_embeddings)
        except Exception as e:
            logger.error(f"Error calling OpenAI Embeddings API at batch {i // batch_size + 1}: {e}")
            raise e
            
    return embeddings
