"""Standalone application, for running and testing the module on its own."""
from fastapi import FastAPI

from app.qbank import router

app = FastAPI(title="SealedPaper - Question Bank Module", version="1.0.0")
app.include_router(router, prefix="/api/v1")
