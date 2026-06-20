import logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

from finsight.utils.logger import setup_logging
from finsight.database.connection import init_db
from finsight.api.routes import router

# Setup logging
setup_logging()
logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Initialize the SQLite tables on startup
    logger.info("Initializing application resources...")
    init_db()
    yield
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
