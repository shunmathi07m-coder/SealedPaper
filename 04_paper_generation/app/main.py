"""Standalone application: question bank module plus paper generation engine."""
from fastapi import FastAPI

from app.papergen import router as papergen_router
from app.qbank import router as qbank_router

app = FastAPI(title="SealedPaper - Paper Generation", version="1.0.0")
app.include_router(qbank_router, prefix="/api/v1")
app.include_router(papergen_router, prefix="/api/v1")
