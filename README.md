# 📊 FinSight AI — Financial Intelligence RAG Engine

FinSight AI is a premium, Retrieval-Augmented Generation (RAG) platform that streamlines financial research. It automatically fetches and parses SEC filings (10-K/10-Q) directly from EDGAR, processes uploaded earnings call transcripts (PDF/TXT), and allows users to perform grounded natural-language queries. The system produces cited, audit-grade answers with inline references mapped directly back to source documents, ensuring transparency and eliminating LLM hallucinations.

---

## 🚀 Key Features

*   **Automated SEC EDGAR Ingestion:** Download and index full-text 10-K and 10-Q filings directly from the SEC database using compliance-friendly rate-limited fetchers.
*   **Transcript Upload Support:** Ingest earnings call transcripts in PDF or TXT formats, parsing structure and chunking pages dynamically.
*   **Hybrid Retrieval Engine:** Combines dense semantic search (ChromaDB + OpenAI Embeddings) with lexical keyword matching (BM25) to capture both high-level context and specific financial figures.
*   **State-of-the-Art Reranking:** Employs a local Cross-Encoder reranker (`cross-encoder/ms-marco-MiniLM-L-6-v2`) to re-score candidate chunks, falling back to an elegant Normalized Score Fusion when offline.
*   **Grounded QA with Citations:** Generates answers via GPT-4o with strict instructions to restrict statements to the retrieved context and append inline source citations (e.g., `[Source: AAPL 2024 10-K, p. 12]`).
*   **Premium Glassmorphic UI:** A beautifully styled custom Streamlit UI featuring a modern dark theme, real-time ingestion status indicators, interactive filters, and an expandable retrieved-source sidebar.
*   **Robust Development Fallbacks:** Features an automated **Mock Mode** that generates deterministic mock embeddings and simulated context answers if an OpenAI API key is not supplied.

---

## 🏗️ Architecture & Data Flow

FinSight AI splits operations into an **Offline Ingestion Pipeline** and an **Online Query Pipeline**:

```mermaid
graph TD
    %% Ingestion Pipeline
    subgraph Ingestion ["Offline Ingestion Pipeline"]
        A[SEC EDGAR API / Upload] -->|Raw HTML / PDF| B[Parser: BS4 / pdfplumber]
        B -->|Clean Text| C[Chunker: ~500 tokens]
        C -->|Text Chunks| D[Embedder: OpenAI text-embedding-3-small]
        D -->|Vector Embeddings| E[(ChromaDB Vector Store)]
        C -->|Document Metadata| F[(SQLite Metadata Audit DB)]
    end

    %% Query Pipeline
    subgraph Query ["Online Query RAG Pipeline"]
        G[User Query] -->|Embed Query| H[OpenAI Embeddings]
        H -->|Semantic Search| E
        G -->|Tokenize Query| I[BM25 Index]
        E -->|Dense Candidates| J[Merge Engine]
        I -->|Sparse Candidates| J
        J -->|Top Candidates| K[Cross-Encoder Reranker]
        K -->|Reranked Context Chunks| L[GPT-4o Answer Generator]
        L -->|Stream Answer + Citations| M[Streamlit Chat UI]
    end
```

---

## 📁 Repository Structure

```directory
├── app.py                     # Custom-styled Streamlit frontend app
├── requirements.txt           # Python application dependencies
├── .env.example               # Template environment configuration file
├── docs/
│   └── FinSight_AI_PRD.md     # Product Requirements Document (PRD)
├── scripts/
│   ├── run_ingest.py          # Command-line interface to trigger ingestion
│   └── run_query.py           # Command-line interface to query the RAG engine
└── finsight/                  # Core Python modules
    ├── api/
    │   ├── main.py            # FastAPI server entry point and CORS settings
    │   └── routes.py          # API route handlers (Ingest, Query, Audit)
    ├── database/
    │   ├── connection.py      # SQLite connection lifecycle & schema setups
    │   └── models.py          # SQLite database schema query operations
    ├── ingestion/
    │   ├── chunker.py         # Text chunking logic with token length safety
    │   ├── edgar_client.py    # SEC EDGAR client and download cache managers
    │   ├── embedder.py        # OpenAI API embeddings caller & Mock embedder
    │   ├── parser.py          # Document text parser (HTML & PDF reader)
    │   └── pipeline.py        # Ingestion pipeline orchestration
    ├── query/
    │   ├── engine.py          # Coordinator for query retrieval & generation
    │   ├── generator.py       # OpenAI LLM answer builder & Mock response generator
    │   └── search.py          # Hybrid BM25 & Semantic Search + Cross-Encoder Reranking
    ├── utils/
    │   └── logger.py          # Custom logging configuration
    ├── config.py              # Application settings, path resolution, and flags
    └── vector_db/
        └── client.py          # ChromaDB Persistent Client & queries wrapper
```

---

## ⚙️ Installation & Setup

### 1. Clone & Initialize
Clone the repository and navigate to the project root:
```bash
git clone https://github.com/your-username/Fin-Rag.git
cd Fin-Rag
```

### 2. Configure Environment
Create a virtual environment, activate it, and install required libraries:
```powershell
# Windows PowerShell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Setup Environment Variables
Copy the `.env.example` file to `.env` and fill in your details:
```powershell
copy .env.example .env
```

Open `.env` and configure:
```env
# OpenAI API Key (Leave empty to enable MOCK_MODE automatically)
OPENAI_API_KEY=sk-proj-YOUR_API_KEY_HERE
LLM_MODEL=gpt-4o
EMBEDDING_MODEL=text-embedding-3-small

# SEC EDGAR requires a user agent identifying your app and email address
SEC_USER_AGENT=FinSightAIUser your-email@example.com

# Database Paths
SQLITE_DB_PATH=./data/finsight.db
CHROMA_DB_PATH=./data/chroma
```

---

## 🚦 How to Run

FinSight AI is built as a split API service and frontend client.

### 1. Run the FastAPI Backend Server
The FastAPI backend manages document ingestion, DB storage, and RAG execution. Start it with:
```powershell
.venv\Scripts\uvicorn.exe finsight.api.main:app --reload --port 8000
```

### 2. Run the Streamlit Frontend Client
In a separate terminal tab (with the virtual environment activated), start the user interface:
```powershell
.venv\Scripts\streamlit.exe run app.py
```
This opens the web browser to `http://localhost:8501`.

---

## 🛠️ CLI Script Commands

For batch operations or headless workflows, you can trigger ingestion and query via command-line scripts:

### Ingestion Script
To fetch a company's SEC filings directly via CLI:
```powershell
python scripts/run_ingest.py --ticker MSFT --form 10-K --year 2024
```
To ingest a local earnings transcript file:
```powershell
python scripts/run_ingest.py --ticker TSLA --form TRANSCRIPT --year 2024 --file path/to/transcript.pdf
```

### Query Script
To run a query directly in the terminal:
```powershell
python scripts/run_query.py "What were Apple's primary risk factors in 2024?" --ticker AAPL --form 10-K --year 2024
```

---

## 💡 Development & Mock Mode

If you do not have an OpenAI API key, or want to test features locally without incurring billing costs:
1. Leave `OPENAI_API_KEY` blank or set `MOCK_MODE=true` in your `.env` file.
2. The embedder will construct **deterministic mock vectors** of length 1536 based on the text hash.
3. The generator will return a **mock RAG answer** compiled of the top retrieved text snippets matched in ChromaDB, together with correct inline source citations.
4. This enables full-pipeline testing (Ingestion -> DB upsert -> Hybrid query search -> Citation rendering) offline or without active OpenAI credits.

---

## 📝 Compliance Notes
*   **EDGAR Rate Limiting:** FinSight AI respects the SEC's limit of 10 requests per second. The client caches downloaded files locally under `data/raw_filings/` to prevent duplicate network hits.
*   **Grounding Prompting:** The LLM's system prompt strictly orders it to avoid extrapolation and answer with `"Insufficient data in index."` if the retrieved source chunks do not provide clear evidence.
