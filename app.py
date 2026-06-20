import streamlit as st
import requests
import json
import os
import re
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
    
    /* Custom citation highlight */
    .citation {
        color: #818cf8;
        font-weight: 600;
        background-color: rgba(99, 102, 241, 0.1);
        padding: 0.1rem 0.3rem;
        border-radius: 4px;
        border: 1px solid rgba(99, 102, 241, 0.25);
    }
    
</style>
""", unsafe_allow_html=True)

# Backend URL config
BACKEND_URL = os.getenv("API_URL", "http://localhost:8000")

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

def trigger_sec_ingest(ticker, form_type, year):
    payload = {"ticker": ticker, "form_type": form_type, "year": int(year)}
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
        return r.status_code == 200, r.json()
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
        sec_year = st.number_input("Filing Year", min_value=2015, max_value=2026, value=2024, step=1, key="sec_y")
        
        if st.button("Download & Ingest SEC Filing", use_container_width=True):
            if not sec_ticker:
                st.error("Please enter a ticker symbol.")
            else:
                success, resp = trigger_sec_ingest(sec_ticker, sec_form, sec_year)
                if success:
                    st.success(f"Ingestion started for {sec_ticker} {sec_form} {sec_year} in background!")
                    st.rerun()
                else:
                    st.error(f"Failed to start ingestion: {resp.get('detail', 'Unknown error')}")
                    
    with ingest_tab2:
        st.caption("Upload earnings transcript (PDF/TXT)")
        trans_ticker = st.text_input("Ticker Symbol", value="TSLA", key="tr_t").upper().strip()
        trans_year = st.number_input("Year", min_value=2015, max_value=2026, value=2024, step=1, key="tr_y")
        trans_quarter = st.selectbox("Quarter (Optional)", [None, 1, 2, 3, 4], format_func=lambda x: f"Q{x}" if x else "N/A", key="tr_q")
        trans_file = st.file_uploader("Upload PDF or TXT transcript", type=["pdf", "txt"])
        
        if st.button("Upload and Ingest Transcript", use_container_width=True):
            if not trans_ticker:
                st.error("Please enter a ticker symbol.")
            elif not trans_file:
                st.error("Please select a file to upload.")
            else:
                with st.spinner("Parsing and indexing transcript..."):
                    success, resp = trigger_transcript_ingest(
                        ticker=trans_ticker,
                        year=trans_year,
                        quarter=trans_quarter,
                        file_name=trans_file.name,
                        file_bytes=trans_file.read()
                    )
                    if success:
                        st.success(f"Transcript ingested! ID: {resp.get('doc_id')}")
                        st.rerun()
                    else:
                        st.error(f"Ingestion failed: {resp.get('detail', 'Unknown error')}")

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

# Layout split for Chat Interface and Sources Sidebar
chat_col, source_col = st.columns([2.2, 1.1])

with chat_col:
    st.markdown("### 💬 RAG Chat Room")
    
    # Render metadata query filters
    with st.expander("🔍 Filter Search Scope & Metadata", expanded=True):
        f_cols = st.columns(3)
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
            # Year filter
            years_list = ["ALL"] + [str(y) for y in range(2020, 2027)]
            filter_year = st.selectbox("Year Filter", years_list)
            selected_year = None if filter_year == "ALL" else int(filter_year)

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
            # Highlight citations inside response dynamically for beautiful display
            formatted_content = content
            # Highlight [Source: XXX XQ Form, p. X] pattern
            import re
            citations = re.findall(r"(\[Source:\s*[^\]]+\])", formatted_content)
            for cit in set(citations):
                formatted_content = formatted_content.replace(cit, f'<span class="citation">{cit}</span>')
                
            st.chat_message("assistant", avatar="🤖").markdown(formatted_content, unsafe_allow_html=True)

    # Chat Input Box
    user_query = st.chat_input("Ask a financial question, e.g., 'Compare AWS and Azure revenue growth guidance'")

    if user_query:
        # Display user input
        st.chat_message("user", avatar="👤").markdown(f"**You:** {user_query}")
        st.session_state.messages.append({"role": "user", "content": user_query})
        
        # Call RAG Engine
        with st.spinner("Searching files & generating verified answer..."):
            result = query_rag(
                query_text=user_query,
                ticker=selected_ticker,
                form_type=selected_form,
                year=selected_year
            )
            
        if "error" in result:
            st.error(result["error"])
        else:
            answer = result["answer"]
            chunks = result.get("chunks", [])
            
            # Highlight citations
            formatted_answer = answer
            citations = re.findall(r"(\[Source:\s*[^\]]+\])", formatted_answer)
            for cit in set(citations):
                formatted_answer = formatted_answer.replace(cit, f'<span class="citation">{cit}</span>')
                
            # Display answer
            st.chat_message("assistant", avatar="🤖").markdown(formatted_answer, unsafe_allow_html=True)
            
            st.session_state.messages.append({"role": "assistant", "content": answer})
            st.session_state.last_chunks = chunks
            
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
                f"[{idx + 1}] {meta['ticker']} {meta['year']} {meta['form_type']} — Page {meta.get('page', 'N/A')}", 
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
