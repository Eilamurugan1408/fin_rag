import asyncio
import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from finsight.utils.logger import setup_logging
from finsight.database.connection import init_db
from finsight.database.keyword_index import backfill_keyword_index
from finsight.api.routes import router
from finsight.ingestion.jobs import serve_jobs

# Setup logging
setup_logging()
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize the SQLite tables on startup
    logger.info("Initializing application resources...")
    init_db()
    backfill_keyword_index()
    stopping = asyncio.Event()
    worker = asyncio.create_task(serve_jobs(stopping))
    try:
        yield
    finally:
        stopping.set()
        await worker
        logger.info("Shutting down application resources...")

app = FastAPI(
    title="FinSight AI",
    description="AI-Powered Financial Intelligence via RAG API",
    version="1.0.0",
    lifespan=lifespan
)

# CORS middleware configuration
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], # Allow all origins for MVP dev
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include main router
app.include_router(router)
