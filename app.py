import streamlit as st
import requests
import json
import os
import re
import threading
import time
from datetime import datetime

# ==========================================
# Page Configuration & Theme Styling
# ==========================================
st.set_page_config(
    page_title="FinSight AI — Financial Intelligence",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Premium Sleek CSS Injection
st.markdown("""
<style>
    /* Google Fonts */
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&family=Outfit:wght@400;500;600;700&display=swap');
    
    /* Global Styles */
    html, body, [class*="css"] {
        font-family: 'Inter', sans-serif;
    }
    
    .stApp {
        background-color: #0b0d10;
        color: #e2e8f0;
    }
    
    h1, h2, h3, .main-title {
        font-family: 'Outfit', sans-serif;
    }
    
    /* Header Logo Styling */
    .header-container {
        display: flex;
        align-items: center;
        margin-bottom: 2rem;
        background: linear-gradient(135deg, rgba(99, 102, 241, 0.15) 0%, rgba(168, 85, 247, 0.15) 100%);
        border: 1px solid rgba(99, 102, 241, 0.2);
        padding: 1.5rem 2rem;
        border-radius: 16px;
        backdrop-filter: blur(10px);
    }
    
    .logo-text {
        font-size: 2.2rem;
        font-weight: 700;
        background: linear-gradient(to right, #818cf8, #c084fc);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin-right: 0.5rem;
    }
    
    .logo-badge {
        background-color: #4f46e5;
        color: white;
        font-size: 0.8rem;
        font-weight: 600;
        padding: 0.2rem 0.6rem;
        border-radius: 9999px;
        text-transform: uppercase;
        letter-spacing: 0.05em;
    }
    
    .subtitle-text {
        color: #94a3b8;
        font-size: 1rem;
        margin-top: 0.25rem;
    }
    
    /* Custom Sidebar styling */
    section[data-testid="stSidebar"] {
        background-color: #0f1218 !important;
        border-right: 1px solid rgba(255, 255, 255, 0.05);
    }
    
    section[data-testid="stSidebar"] h2 {
        color: #818cf8;
        font-size: 1.25rem;
        border-bottom: 1px solid rgba(255, 255, 255, 0.05);
        padding-bottom: 0.5rem;
        margin-bottom: 1rem;
    }

    /* Cards Layout */
    .glass-card {
        background: rgba(255, 255, 255, 0.03);
        border: 1px solid rgba(255, 255, 255, 0.05);
        border-radius: 12px;
        padding: 1.25rem;
        margin-bottom: 1rem;
        transition: transform 0.2s ease, border-color 0.2s ease;
    }
    
    .glass-card:hover {
        border-color: rgba(99, 102, 241, 0.3);
        background: rgba(255, 255, 255, 0.04);
    }
    
    /* Ingestion Status Badges */
    .badge-processed {
        background-color: rgba(16, 185, 129, 0.2);
        color: #10b981;
        padding: 0.15rem 0.5rem;
        border-radius: 6px;
        font-size: 0.75rem;
        font-weight: 600;
    }
    
    .badge-pending {
        background-color: rgba(245, 158, 11, 0.2);
        color: #f59e0b;
        padding: 0.15rem 0.5rem;
        border-radius: 6px;
        font-size: 0.75rem;
        font-weight: 600;
    }
    
    .badge-failed {
        background-color: rgba(239, 68, 68, 0.2);
        color: #ef4444;
        padding: 0.15rem 0.5rem;
        border-radius: 6px;
        font-size: 0.75rem;
        font-weight: 600;
    }
    
</style>
""", unsafe_allow_html=True)

# Backend URL config
BACKEND_URL = os.getenv("API_URL", "http://localhost:8000")

def link_citations(text, chunks):
    """Attach each numbered citation to the passage from that answer's sources."""
    source_urls = {str(number): chunk.get("source_url") for number, chunk in enumerate(chunks, start=1)}

    def link(match):
        number = match.group(1)
        source_url = source_urls.get(number)
        if source_url:
            return f"[Source {number}]({BACKEND_URL.rstrip('/')}{source_url})"
        return "[Source unavailable]"

    return re.sub(r"\[Source: ([1-9]\d*)\]", link, text)


def source_label(meta):
    year = f"FY{meta['fiscal_year']}" if meta.get("fiscal_year") else meta["year"]
    quarter = f" Q{meta['fiscal_quarter']}" if meta.get("fiscal_quarter") else ""
    return f"{meta['ticker']} {year}{quarter} {meta['form_type']}"

# ==========================================
# API Helper Functions
# ==========================================
def get_companies():
    try:
        r = requests.get(f"{BACKEND_URL}/api/v1/companies", timeout=5)
        if r.status_code == 200:
            return r.json().get("companies", [])
    except Exception:
        pass
    return []

def get_documents(ticker=None):
    try:
        params = {}
        if ticker:
            params["ticker"] = ticker
        r = requests.get(f"{BACKEND_URL}/api/v1/documents", params=params, timeout=5)
        if r.status_code == 200:
            return r.json().get("documents", [])
    except Exception:
        pass
    return []

def query_rag(query_text, ticker=None, form_type=None, year=None):
    payload = {
        "query": query_text,
        "ticker": ticker if ticker else None,
        "form_type": form_type if form_type else None,
        "year": int(year) if year else None,
        "n_results": 8
    }
    try:
        r = requests.post(f"{BACKEND_URL}/api/v1/query", json=payload, timeout=30)
        if r.status_code == 200:
            return r.json()
        else:
            return {"error": f"API Error ({r.status_code}): {r.text}"}
    except Exception as e:
        return {"error": f"Failed to connect to backend: {e}"}

def stream_rag_query(query_text, ticker=None, form_type=None, fiscal_year=None, fiscal_quarter=None):
    """
    Calls the SSE streaming query endpoint. Returns (token_generator, sources_holder, error_holder).
    - token_generator yields text deltas, suitable for st.write_stream().
    - sources_holder["chunks"] is populated with the retrieved chunks once the 'sources' event arrives.
    - error_holder["detail"] is populated if an 'error' event or connection failure occurs.
    """
    payload = {
        "query": query_text,
        "ticker": ticker if ticker else None,
        "form_type": form_type if form_type else None,
        "fiscal_year": fiscal_year,
        "fiscal_quarter": fiscal_quarter,
        "n_results": 8
    }
    sources_holder = {"chunks": []}
    error_holder = {"detail": None}

    def token_generator():
        try:
            with requests.post(
                f"{BACKEND_URL}/api/v1/query/stream", json=payload, stream=True, timeout=60
            ) as r:
                if r.status_code != 200:
                    error_holder["detail"] = f"API Error ({r.status_code}): {r.text}"
                    return
                event_type = None
                for line in r.iter_lines(decode_unicode=True):
                    if not line:
                        continue
                    if line.startswith("event:"):
                        event_type = line[len("event:"):].strip()
                    elif line.startswith("data:"):
                        data_str = line[len("data:"):].strip()
                        try:
                            data = json.loads(data_str)
                        except json.JSONDecodeError:
                            continue
                        if event_type == "sources":
                            sources_holder["chunks"] = data.get("chunks", [])
                        elif event_type == "token":
                            text = data.get("text", "")
                            if text:
                                yield text
                        elif event_type == "error":
                            error_holder["detail"] = data.get("detail", "Unknown error")
        except Exception as e:
            error_holder["detail"] = f"Failed to connect to backend: {e}"

    return token_generator(), sources_holder, error_holder

def _comparative_stream_worker(key, query_text, ticker, form_type, fiscal_year, fiscal_quarter, state):
    """
    Runs one SSE query scoped to a single ticker and accumulates results into state[key],
    so two of these can run concurrently in background threads for comparative mode.
    state[key] = {"text": str, "chunks": list, "error": str|None, "done": bool}
    """
    state[key] = {"text": "", "chunks": [], "error": None, "done": False}
    payload = {
        "query": query_text,
        "ticker": ticker,
        "form_type": form_type if form_type else None,
        "fiscal_year": fiscal_year,
        "fiscal_quarter": fiscal_quarter,
        "n_results": 8
    }
    try:
        with requests.post(
            f"{BACKEND_URL}/api/v1/query/stream", json=payload, stream=True, timeout=60
        ) as r:
            if r.status_code != 200:
                state[key]["error"] = f"API Error ({r.status_code}): {r.text}"
                return
            event_type = None
            for line in r.iter_lines(decode_unicode=True):
                if not line:
                    continue
                if line.startswith("event:"):
                    event_type = line[len("event:"):].strip()
                elif line.startswith("data:"):
                    try:
                        data = json.loads(line[len("data:"):].strip())
                    except json.JSONDecodeError:
                        continue
                    if event_type == "sources":
                        state[key]["chunks"] = data.get("chunks", [])
                    elif event_type == "token":
                        state[key]["text"] += data.get("text", "")
                    elif event_type == "error":
                        state[key]["error"] = data.get("detail", "Unknown error")
    except Exception as e:
        state[key]["error"] = f"Failed to connect to backend: {e}"
    finally:
        state[key]["done"] = True

def trigger_sec_ingest(ticker, form_type, fiscal_year, fiscal_quarter=None):
    payload = {
        "ticker": ticker, "form_type": form_type,
        "fiscal_year": fiscal_year, "fiscal_quarter": fiscal_quarter,
    }
    try:
        r = requests.post(f"{BACKEND_URL}/api/v1/ingest", json=payload, timeout=10)
        return r.status_code == 200, r.json()
    except Exception as e:
        return False, {"detail": str(e)}

def trigger_transcript_ingest(ticker, year, quarter, file_name, file_bytes):
    # Prepare multipart form upload
    files = {"file": (file_name, file_bytes, "application/pdf")}
    data = {"ticker": ticker, "year": int(year)}
    if quarter:
        data["quarter"] = int(quarter)
        
    try:
        r = requests.post(
            f"{BACKEND_URL}/api/v1/ingest/transcript",
            data=data,
            files=files,
            timeout=30
        )
        return r.ok, r.json()
    except Exception as e:
        return False, {"detail": str(e)}

# ==========================================
# Sidebar layout: Ingestion Dashboard & Audit
# ==========================================
with st.sidebar:
    st.markdown("## 📥 Ingest Documents")
    
    ingest_tab1, ingest_tab2 = st.tabs(["EDGAR (SEC)", "Transcript Upload"])
    
    with ingest_tab1:
        st.caption("Pull 10-K/10-Q filings directly from SEC EDGAR")
        sec_ticker = st.text_input("Ticker Symbol", value="AAPL", key="sec_t").upper().strip()
        sec_form = st.selectbox("Form Type", ["10-K", "10-Q"], key="sec_f")
        sec_year = st.number_input("Fiscal year", min_value=1900, max_value=9998, value=2024, step=1, key="sec_y")
        sec_quarter = None
        if sec_form == "10-Q":
            sec_quarter = st.selectbox("Fiscal quarter", [None, 1, 2, 3], format_func=lambda x: f"Q{x}" if x else "All")

        if st.button("Download & Index SEC Filings", use_container_width=True):
            if not sec_ticker:
                st.error("Please enter a ticker symbol.")
            else:
                success, resp = trigger_sec_ingest(sec_ticker, sec_form, sec_year, sec_quarter)
                if success:
                    st.success(resp["message"])
                    st.rerun()
                else:
                    st.error(f"Failed to start ingestion: {resp.get('detail', 'Unknown error')}")
                    
    with ingest_tab2:
        st.caption("Upload earnings transcript (PDF/TXT)")
        trans_ticker = st.text_input("Ticker Symbol", value="TSLA", key="tr_t").upper().strip()
        trans_year = st.number_input("Transcript fiscal year", min_value=1900, max_value=9998, value=2024, step=1, key="tr_y")
        trans_quarter = st.selectbox("Quarter (Optional)", [None, 1, 2, 3, 4], format_func=lambda x: f"Q{x}" if x else "N/A", key="tr_q")
        trans_file = st.file_uploader("Upload PDF or TXT transcript", type=["pdf", "txt"])
        
        if st.button("Upload and Ingest Transcript", use_container_width=True):
            if not trans_ticker:
                st.error("Please enter a ticker symbol.")
            elif not trans_file:
                st.error("Please select a file to upload.")
            else:
                with st.spinner("Uploading transcript…"):
                    success, resp = trigger_transcript_ingest(
                        ticker=trans_ticker,
                        year=trans_year,
                        quarter=trans_quarter,
                        file_name=trans_file.name,
                        file_bytes=trans_file.read()
                    )
                    if success:
                        st.success(resp["message"])
                        st.rerun()
                    else:
                        st.error(f"Ingestion failed: {resp.get('detail', 'Unknown error')}")

    st.markdown("## Ingestion jobs")
    st.button("Refresh jobs", key="refresh_ingestion_jobs")
    try:
        response = requests.get(f"{BACKEND_URL}/api/v1/ingest/jobs", params={"limit": 8}, timeout=3)
        response.raise_for_status()
        recent_jobs = response.json()["jobs"]
    except (requests.RequestException, ValueError):
        st.caption("Could not load ingestion jobs.")
        recent_jobs = []

    for job in recent_jobs:
        quarter = f" Q{job['fiscal_quarter']}" if job["fiscal_quarter"] else ""
        status = "Retry scheduled" if job["status"] == "queued" and job["last_error"] else job["status"].capitalize()
        st.write(f"{job['ticker']} {job['form_type']} FY{job['fiscal_year']}{quarter} · {status}")
        if job["last_error"]:
            st.caption(job["last_error"])
        if job["status"] == "failed" and st.button("Retry import", key=f"retry_{job['id']}"):
            try:
                response = requests.post(f"{BACKEND_URL}/api/v1/ingest/jobs/{job['id']}/retry", timeout=3)
                response.raise_for_status()
                st.rerun()
            except requests.RequestException:
                st.error("Could not retry the ingestion job.")

    st.markdown("## 📋 Ingested Corpora")
    
    companies = get_companies()
    if not companies:
        st.warning("No companies registered in database yet.")
    else:
        # Ticker selection selector for document audit list
        audit_ticker = st.selectbox("Audit Documents for Ticker", ["All"] + [c["ticker"] for c in companies])
        target_ticker = None if audit_ticker == "All" else audit_ticker
        
        docs = get_documents(ticker=target_ticker)
        if not docs:
            st.info("No documents found for selection.")
        else:
            for d in docs[:12]: # Show last 12 docs to keep sidebar clean
                status = d["status"]
                if status == "PROCESSED":
                    badge = f'<span class="badge-processed">PROCESSED</span>'
                elif status == "PENDING":
                    badge = f'<span class="badge-pending">PENDING</span>'
                else:
                    badge = f'<span class="badge-failed">FAILED</span>'
                
                # Format a display title
                q_suffix = f" {d.get('processed_at')[:10]}" if d.get('processed_at') else ""
                st.markdown(f"""
                <div class="glass-card" style="padding: 0.75rem; margin-bottom: 0.5rem; font-size: 0.85rem;">
                    <strong>{d['ticker']} — {d['form_type']}</strong><br/>
                    Filing Date: {d['filing_date']}<br/>
                    Status: {badge}
                </div>
                """, unsafe_allow_html=True)
            if len(docs) > 12:
                st.caption(f"And {len(docs) - 12} more documents...")

# ==========================================
# Main Layout: Chat Interface & Sources Sidebar
# ==========================================

# Sleek Premium Banner Header
st.markdown("""
<div class="header-container">
    <div style="display: flex; flex-direction: column;">
        <div style="display: flex; align-items: center;">
            <span class="logo-text">FinSight AI</span>
            <span class="logo-badge">RAG Engine</span>
        </div>
        <div class="subtitle-text">Retrieval-Augmented Financial Intelligence Engine • Grounded Multi-Turn Analysis</div>
    </div>
</div>
""", unsafe_allow_html=True)

# Check backend server status
try:
    health_req = requests.get(f"{BACKEND_URL}/health", timeout=2)
    backend_online = health_req.status_code == 200
except Exception:
    backend_online = False

if not backend_online:
    st.error("🚨 **Error: Backend API Server is Offline**")
    st.info("FinSight AI relies on its FastAPI backend to parse documents, compute embeddings, and search ChromaDB. Please start the server by running this command in your terminal:\n\n```powershell\n.venv\\Scripts\\uvicorn.exe finsight.api.main:app --reload\n```")
    st.stop()

# Conversation history state initialization
if "messages" not in st.session_state:
    st.session_state.messages = []
if "last_chunks" not in st.session_state:
    st.session_state.last_chunks = []

# Top-level mode tabs: single-company chat vs. two-company comparative analysis
main_tab1, main_tab2 = st.tabs(["💬 Single-Company Chat", "⚖️ Comparative Analysis"])

with main_tab1:
    # Layout split for Chat Interface and Sources Sidebar
    chat_col, source_col = st.columns([2.2, 1.1])

    with chat_col:
        st.markdown("### 💬 RAG Chat Room")

        # Render metadata query filters
        with st.expander("🔍 Filter Search Scope & Metadata", expanded=True):
            f_cols = st.columns(4)
            with f_cols[0]:
                # Company filter
                comp_list = ["ALL"] + [c["ticker"] for c in get_companies()]
                filter_ticker = st.selectbox("Ticker Filter", comp_list)
                selected_ticker = None if filter_ticker == "ALL" else filter_ticker
            with f_cols[1]:
                # Form Type filter
                selected_form = st.selectbox("Document Type Filter", ["ALL", "10-K", "10-Q", "TRANSCRIPT"])
                selected_form = None if selected_form == "ALL" else selected_form
            with f_cols[2]:
                selected_year = st.number_input("Fiscal year", min_value=1900, max_value=9998, value=None, placeholder="Any year")
            with f_cols[3]:
                selected_quarter = st.selectbox("Fiscal quarter", [None, 1, 2, 3, 4], format_func=lambda x: f"Q{x}" if x else "Any quarter", key="chat_quarter")

        # Clear chat session
        if st.button("🧹 Clear Chat History", key="clear"):
            st.session_state.messages = []
            st.session_state.last_chunks = []
            st.rerun()

        # Display chat messages
        for msg in st.session_state.messages:
            role = msg["role"]
            content = msg["content"]

            if role == "user":
                st.chat_message("user", avatar="👤").markdown(f"**You:** {content}")
            else:
                formatted_content = link_citations(content, msg.get("chunks", []))
                st.chat_message("assistant", avatar="🤖").markdown(formatted_content)

        # Chat Input Box
        user_query = st.chat_input("Ask a financial question, e.g., 'What were the primary risk factors?'", key="single_chat_input")

        if user_query:
            # Display user input
            st.chat_message("user", avatar="👤").markdown(f"**You:** {user_query}")
            st.session_state.messages.append({"role": "user", "content": user_query})

            # Call RAG Engine with streaming tokens
            token_gen, sources_holder, error_holder = stream_rag_query(
                query_text=user_query,
                ticker=selected_ticker,
                form_type=selected_form,
                fiscal_year=selected_year,
                fiscal_quarter=selected_quarter,
            )

            with st.chat_message("assistant", avatar="🤖"):
                answer = st.write_stream(token_gen)

            if error_holder["detail"]:
                st.error(error_holder["detail"])
            else:
                st.session_state.messages.append({
                    "role": "assistant", "content": answer, "chunks": sources_holder["chunks"],
                })
                st.session_state.last_chunks = sources_holder["chunks"]

                # Force rerun to keep columns synchronous
                st.rerun()

    # Side panel display for retrieved source text chunks
    with source_col:
        st.markdown("### 🔍 Retrieved Sources")

        chunks = st.session_state.last_chunks
        if not chunks:
            st.info("Sources panel is empty. Submit a query in the Chat Room to retrieve relevant source chunks.")
        else:
            st.caption(f"Retrieved {len(chunks)} source chunks, reranked for this query:")

            for idx, chunk in enumerate(chunks):
                meta = chunk["metadata"]
                distance = chunk.get("distance", 0.0)

                # Label the similarity / relevance
                rel_label = f"Distance: {distance:.4f}" if distance > 0 else "BM25 Match"

                with st.expander(
                    f"[{idx + 1}] {source_label(meta)} — Page {meta.get('page') or 'N/A'}",
                    expanded=(idx == 0) # Expand only first one by default
                ):
                    st.markdown(f"""
                    <div style="font-size: 0.8rem; color: #94a3b8; margin-bottom: 0.5rem; display: flex; justify-content: space-between;">
                        <span><strong>Source Type:</strong> {meta['form_type']}</span>
                        <span><strong>Relevance:</strong> {rel_label}</span>
                    </div>
                    """, unsafe_allow_html=True)
                    st.write(chunk["text"])

                    # Check for doc url mapping
                    if meta.get("doc_id"):
                        # Quick display of details
                        st.caption(f"Chunk ID: {chunk['id']}")

with main_tab2:
    st.markdown("### ⚖️ Comparative Analysis")
    st.caption("Ask one question, answered independently and grounded for two companies side-by-side.")

    comp_ticker_options = [c["ticker"] for c in get_companies()]

    if len(comp_ticker_options) < 2:
        st.info("Ingest documents for at least two companies (via the sidebar) to use comparative mode.")
    else:
        cc1, cc2, cc3, cc4, cc5 = st.columns(5)
        with cc1:
            comp_ticker_a = st.selectbox("Company A", comp_ticker_options, index=0, key="comp_ticker_a")
        with cc2:
            default_b_idx = 1 if len(comp_ticker_options) > 1 else 0
            comp_ticker_b = st.selectbox("Company B", comp_ticker_options, index=default_b_idx, key="comp_ticker_b")
        with cc3:
            comp_form_sel = st.selectbox("Document Type", ["ALL", "10-K", "10-Q", "TRANSCRIPT"], key="comp_form")
            comp_form = None if comp_form_sel == "ALL" else comp_form_sel
        with cc4:
            comp_year = st.number_input("Fiscal year", min_value=1900, max_value=9998, value=None, placeholder="Any year", key="comp_year")
        with cc5:
            comp_quarter = st.selectbox("Fiscal quarter", [None, 1, 2, 3, 4], format_func=lambda x: f"Q{x}" if x else "Any quarter", key="comp_quarter")

        comp_query = st.text_input(
            "Comparison question",
            placeholder="e.g. What did management say about revenue growth guidance?",
            key="comp_query_input"
        )

        same_ticker = comp_ticker_a == comp_ticker_b
        if same_ticker:
            st.warning("Choose two different companies to compare.")

        if st.button("⚖️ Compare", use_container_width=True, disabled=same_ticker):
            if not comp_query.strip():
                st.warning("Enter a question to compare.")
            else:
                # Run both single-ticker streams concurrently in background threads
                state = {}
                threads = [
                    threading.Thread(
                        target=_comparative_stream_worker,
                        args=("a", comp_query, comp_ticker_a, comp_form, comp_year, comp_quarter, state),
                        daemon=True
                    ),
                    threading.Thread(
                        target=_comparative_stream_worker,
                        args=("b", comp_query, comp_ticker_b, comp_form, comp_year, comp_quarter, state),
                        daemon=True
                    ),
                ]
                for t in threads:
                    t.start()

                live_col_a, live_col_b = st.columns(2)
                with live_col_a:
                    st.markdown(f"#### {comp_ticker_a}")
                    ph_a = st.empty()
                with live_col_b:
                    st.markdown(f"#### {comp_ticker_b}")
                    ph_b = st.empty()

                while not (state.get("a", {}).get("done") and state.get("b", {}).get("done")):
                    ph_a.markdown((state.get("a", {}).get("text", "") or "_Thinking..._") + " ▌", unsafe_allow_html=True)
                    ph_b.markdown((state.get("b", {}).get("text", "") or "_Thinking..._") + " ▌", unsafe_allow_html=True)
                    time.sleep(0.05)

                for t in threads:
                    t.join()

                # Persist the finished comparison so it survives reruns (e.g. sidebar actions, tab switches)
                st.session_state.comp_result = {
                    "query": comp_query,
                    "ticker_a": comp_ticker_a,
                    "text_a": state["a"]["text"],
                    "chunks_a": state["a"]["chunks"],
                    "error_a": state["a"]["error"],
                    "ticker_b": comp_ticker_b,
                    "text_b": state["b"]["text"],
                    "chunks_b": state["b"]["chunks"],
                    "error_b": state["b"]["error"],
                }
                st.rerun()

    # Render the last completed comparison from session state
    if "comp_result" in st.session_state:
        res = st.session_state.comp_result
        st.markdown("---")
        st.markdown(f"**Q:** {res['query']}")

        ans_col_a, ans_col_b = st.columns(2)
        for col, key in ((ans_col_a, "a"), (ans_col_b, "b")):
            with col:
                chunks = res[f"chunks_{key}"]
                st.markdown(f"#### {res[f'ticker_{key}']}")
                if res[f"error_{key}"]:
                    st.error(res[f"error_{key}"])
                else:
                    st.markdown(link_citations(res[f"text_{key}"], chunks) or "_No answer generated._")

                with st.expander(f"🔍 {res[f'ticker_{key}']} Sources ({len(chunks)})"):
                    if not chunks:
                        st.caption("No source chunks retrieved.")
                    for idx, chunk in enumerate(chunks):
                        meta = chunk["metadata"]
                        st.markdown(f"**[{idx + 1}] {source_label(meta)} — p. {meta.get('page') or 'N/A'}**")
                        snippet = chunk["text"].strip()
                        st.caption(snippet[:300] + ("..." if len(snippet) > 300 else ""))

        if st.button("🧹 Clear Comparison", key="clear_comp"):
            del st.session_state.comp_result
            st.rerun()
