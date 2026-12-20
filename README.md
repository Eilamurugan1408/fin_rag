# 📊 FinSight AI — Financial Intelligence RAG Engine

FinSight AI is a premium, Retrieval-Augmented Generation (RAG) platform that streamlines financial research. It automatically fetches and parses SEC filings (10-K/10-Q) directly from EDGAR, processes uploaded earnings call transcripts (PDF/TXT), and allows users to perform grounded natural-language queries. The system produces cited, audit-grade answers with inline references mapped directly back to source documents, ensuring transparency and eliminating LLM hallucinations.

---

## 🚀 Key Features

*   **Automated SEC EDGAR Ingestion:** Download and index each 10-K or 10-Q by accession number. Select a fiscal year to ingest all matching filings, or select a fiscal quarter to ingest only matching 10-Qs.
*   **Transcript Upload Support:** Ingest earnings call transcripts in PDF or TXT formats, parsing structure and chunking pages dynamically.
*   **Recoverable Ingestion:** SEC imports and transcript uploads enter a SQLite job queue. The worker resumes interrupted jobs after a restart and retries failed attempts with a short delay. The dashboard shows job status and lets you retry a failed import.
*   **Hybrid Retrieval Engine:** Combines dense search in ChromaDB with BM25-ranked keyword matches from a persistent SQLite FTS5 index. Both searches apply ticker, form, and fiscal-period filters before reranking.
*   **SEC Financial Calculations:** Calculate gross, operating, and net margins or compare reported growth by fiscal period. Each result links to its SEC XBRL inputs and original filings.
*   **State-of-the-Art Reranking:** Employs a local Cross-Encoder reranker (`cross-encoder/ms-marco-MiniLM-L-6-v2`) to re-score candidate chunks, falling back to an elegant Normalized Score Fusion when offline.
*   **Grounded QA with Citations:** The live model proposes excerpts from numbered passages. FinSight checks the entire quoted sentence and verifies numeric values, units, and fiscal periods before displaying it. Each citation opens the exact indexed excerpt, with its PDF page number when available.
    Re-ingest previously indexed PDFs to recover their page numbers.
*   **Premium Glassmorphic UI:** A Next.js/React dark-themed dashboard with streaming chat responses, real-time ingestion status indicators, interactive filters, an expandable retrieved-source sidebar, and a two-company comparative analysis mode. (A legacy Streamlit UI is still included in `app.py`.)
*   **Streaming Answers:** The Server-Sent Events endpoint (`/api/v1/query/stream`) sends retrieved passages first, then delivers checked claims as complete excerpts.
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
        C -->|Searchable passages| I[(SQLite FTS5 Index)]
    end

    %% Query Pipeline
    subgraph Query ["Online Query RAG Pipeline"]
        G[User Query] -->|Embed Query| H[OpenAI Embeddings]
        H -->|Semantic Search| E
        G -->|Ranked keyword lookup| I
        E -->|Dense Candidates| J[Merge Engine]
        I -->|Sparse Candidates| J
        J -->|Top Candidates| K[Cross-Encoder Reranker]
        K -->|Reranked Context Chunks| L[GPT-4o Answer Generator]
        L -->|SSE Token Stream + Citations| M[Next.js Chat UI]
    end
```

---

## 📁 Repository Structure

```directory
├── frontend/                  # Next.js/React dashboard (primary UI)
│   ├── app/                   # App Router pages, layout, global styles
│   ├── components/            # Header, sidebar, chat panel, comparative panel, etc.
│   └── lib/                   # API client + SSE streaming client
├── app.py                     # Legacy Streamlit frontend app
├── requirements.txt           # Python application dependencies
├── requirements-dev.txt       # + pytest/httpx for running the test suite
├── .env.example               # Template environment configuration file
├── tests/                     # Pytest suite (chunker, search, generator, EDGAR retry, API routes)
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

### 2. Run the Next.js Frontend
In a separate terminal tab, install dependencies once and start the dev server:
```powershell
cd frontend
npm install
copy .env.local.example .env.local
npm run dev
```
This opens the dashboard at `http://localhost:3000`. `.env.local` sets `NEXT_PUBLIC_API_URL` (defaults to `http://localhost:8000`, matching the backend above).

For a production build: `npm run build` then `npm run start`.

### 2b. (Legacy) Run the Streamlit Frontend
The original Streamlit UI in `app.py` still works and talks to the same backend:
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
python scripts/run_ingest.py --ticker MSFT --form 10-K --fiscal-year 2024
python scripts/run_ingest.py --ticker MSFT --form 10-Q --fiscal-year 2024
```
To ingest a local earnings transcript file:
```powershell
python scripts/run_ingest.py --ticker TSLA --form TRANSCRIPT --year 2024 --file path/to/transcript.pdf
```

### Query Script
To run a query directly in the terminal:
```powershell
python scripts/run_query.py "What were Apple's primary risk factors in 2024?" --ticker AAPL --form 10-K --fiscal-year 2024
python scripts/run_query.py "What drove the change in cash flow?" --ticker MSFT --form 10-Q --fiscal-year 2024 --fiscal-quarter 2
```

SEC ingestion reads the fiscal year and quarter from XBRL and stores them alongside the reporting period end and filing date. Annual reports appear in fiscal-year searches. Use a quarter filter for quarterly filings and transcripts. Re-ingest existing records to add fiscal filters to their indexed passages.

FinSight requires a Python SQLite build with FTS5 enabled. The first API or CLI query startup copies previously indexed passages from Chroma to SQLite in batches without running the embedding model again.

Both ingestion endpoints return a job ID after the upload or request has been saved. Transcript uploads return HTTP 202. Fetch `GET /api/v1/ingest/jobs/{job_id}` for status and resulting document IDs. After three failed attempts, use the dashboard or `POST /api/v1/ingest/jobs/{job_id}/retry` to resume the job. The API and CLI coordinate through the same local SQLite queue and process one import at a time.

---

## 💡 Development & Mock Mode

If you do not have an OpenAI API key, or want to test features locally without incurring billing costs:
1. Leave `OPENAI_API_KEY` blank or set `MOCK_MODE=true` in your `.env` file.
2. The embedder will construct **deterministic mock vectors** of length 1536 based on the text hash.
3. The generator will return a **mock RAG answer** compiled of the top retrieved text snippets matched in ChromaDB, together with correct inline source citations.
4. This enables full-pipeline testing (Ingestion -> DB upsert -> Hybrid query search -> Citation rendering) offline or without active OpenAI credits.

---

## ✅ Running Tests

The test suite runs fully offline (mock mode + monkeypatched network/DB calls — no OpenAI, SEC EDGAR, or ChromaDB access needed) and never touches the real `data/` directory:
```powershell
pip install -r requirements-dev.txt
pytest
```
Coverage: chunking boundaries/overlap, hybrid search merge & score-fusion ranking, mock-mode answer generation (streaming and non-streaming), EDGAR retry/backoff behavior, SQLite CRUD operations, and FastAPI route contracts (validation, error handling, SSE streaming).

## RAG Evaluation

Run the evaluation from the repository root with the development requirements installed.

```powershell
python scripts/run_rag_eval.py
python scripts/run_rag_eval.py --json
python scripts/run_rag_eval.py --mode live --top-k 4 --json
```

The [evaluation dataset](evals/msft-fy24.json) contains short factual summaries sourced from two Microsoft SEC filings and two earnings-call transcripts. The manifest records the original source URLs, known answers, and exact evidence passages in the local fixtures. The nine cases include six supported questions, two unsupported questions with related context, and one unsupported question with an empty fiscal filter result.

The runner ingests the fixtures into temporary SQLite and Chroma indexes and calls the query and source APIs. By default it uses FinSight's offline mock mode. Live mode uses the configured OpenAI embedding and answer models, sends fixture text to OpenAI, and requires an API key.

| Metric | What passes |
|---|---|
| Evidence recall@k | Each required passage appears in the first k retrieved chunks from the expected document. |
| Known-answer match | The answer contains an accepted wording or value for every expected fact. |
| Citation resolution | Each numbered citation links to an API response containing the exact retrieved passage. |
| Required passages cited | Each required evidence passage is linked by a resolved citation. |
| Abstention | An unsupported question gets exactly `Insufficient data in index.`. A separate score covers unsupported questions that still retrieved passages. |

The default run reports misses and exits successfully when the evaluation completes. Add `--strict` to exit with status 1 if any scored check misses. Mock mode provides a reproducible pipeline baseline. It currently returns related snippets for unsupported questions with context, so the default fixture set exposes abstention misses in strict mode.

Live numeric answers require a verbatim sentence with explicit units and a reporting period supported by the cited passage and its fiscal metadata. The verifier accepts exact scale conversions such as `$2 billion` and `$2,000 million`, and distinguishes percentages from percentage points. Ambiguous figures, derived calculations, and figures from a conflicting period are omitted. If some claims pass, the API returns those excerpts with a partial-answer note. If none pass, it returns `Insufficient data in index.`

## SEC Financial Calculations

Open **Financial calculations** in the Next.js dashboard or send a request to `POST /api/v1/financials/calculate`. The calculator retrieves SEC Company Facts directly. It works independently of document ingestion and OpenAI.

```json
{
  "ticker": "MSFT",
  "calculation": "revenue_growth",
  "fiscal_year": 2024,
  "fiscal_quarter": 2,
  "comparison": "yoy"
}
```

- Margins divide reported gross profit, operating income, or net income by revenue from the same filing and date range.
- Growth calculates `(current − prior) ÷ prior × 100` for revenue, gross profit, operating income, or net income. Comparisons use the same US GAAP concept and currency. Leave the quarter blank for full-year growth, or use `qoq` to compare with the previous fiscal quarter.
- When Q4 has no standalone fact, the calculator can subtract the nine months through Q3 from full-year totals if the inputs share the same concept, currency, and fiscal start date.
- Each input shows its exact reported amount, currency, and covered dates, plus links to its filing accession and SEC XBRL concept. Missing, ambiguous, or incompatible facts and zero denominators return a calculation error.

### Side-by-side SEC comparison

Open **Comparative Analysis → SEC figures** or send a request to `POST /api/v1/financials/compare`. Set a separate fiscal period for the second company when the two fiscal calendars use different labels for the same reporting window.

```json
{
  "calculation": "operating_margin",
  "companies": [
    {"ticker": "MSFT", "fiscal_year": 2024, "fiscal_quarter": 3},
    {"ticker": "AAPL", "fiscal_year": 2024, "fiscal_quarter": 2}
  ]
}
```

Each company gets its own result and cited inputs. A percentage-point difference is available when both calculations use the same reported currency, the same period length category, and start and end dates within seven days of each other. Growth compares both the current and prior reporting windows. If a company is missing facts or the reported inputs are incompatible, FinSight shows the available figures with the reason the difference is unavailable.

---

## 📝 Compliance Notes
*   **EDGAR Rate Limiting:** FinSight AI respects the SEC's limit of 10 requests per second. The client caches downloaded files locally under `data/raw_filings/` to prevent duplicate network hits.
*   **EDGAR Retry Policy:** Transient failures (429 rate-limit, 5xx server errors, timeouts, connection errors) are retried up to 3 times with exponential backoff (1s, 2s, 4s). Non-retryable client errors (e.g. 404) fail immediately.
*   **Grounding Prompting:** The LLM's system prompt strictly orders it to avoid extrapolation and answer with `"Insufficient data in index."` if the retrieved source chunks do not provide clear evidence.
