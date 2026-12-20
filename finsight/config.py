import os
from pathlib import Path
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

BASE_DIR = Path(__file__).resolve().parent.parent

# OpenAI Configurations
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "gpt-4o")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "text-embedding-3-small")

# Mock Mode (Automatically enable if OPENAI_API_KEY is missing or if explicitly set to true)
MOCK_MODE = os.getenv("MOCK_MODE", "false").lower() == "true" or not OPENAI_API_KEY

# SEC EDGAR Configurations
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "FinSightAIUser admin@finsight-ai.internal")

# DB Path Configuration
SQLITE_DB_PATH = os.getenv("SQLITE_DB_PATH", "./data/finsight.db")
CHROMA_DB_PATH = os.getenv("CHROMA_DB_PATH", "./data/chroma")

# Resolve absolute paths
SQLITE_DB_PATH_ABS = Path(BASE_DIR / SQLITE_DB_PATH).resolve()
CHROMA_DB_PATH_ABS = Path(BASE_DIR / CHROMA_DB_PATH).resolve()

# Cache directory for SEC filings downloads to avoid hitting the SEC website repeatedly
RAW_CACHE_DIR = (BASE_DIR / os.getenv("RAW_CACHE_DIR", "./data/raw_filings")).resolve()

# Create directories if they do not exist
SQLITE_DB_PATH_ABS.parent.mkdir(parents=True, exist_ok=True)
CHROMA_DB_PATH_ABS.mkdir(parents=True, exist_ok=True)
RAW_CACHE_DIR.mkdir(parents=True, exist_ok=True)
