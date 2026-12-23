"""Standalone app and the `install` hook for the existing SealedPaper backend."""
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from .api import router
from .client import ChainClient, ChainError, ContractRejected
from .commitments import Salter
from .config import Settings
from .service import AuditService, Conflict, NotFound


def build_service(settings: Settings) -> AuditService:
    engine = create_engine(settings.database_url, pool_pre_ping=True)
    chain = ChainClient(settings.rpc_url, settings.chain_id, settings.contract_address,
                        settings.private_key, settings.deploy_block,
                        settings.confirmations, settings.log_chunk)
    return AuditService(sessionmaker(engine, expire_on_commit=False), chain,
                        Salter(settings.reference_pepper))


def install(app: FastAPI, service: AuditService):
    app.state.audit_service = service
    app.include_router(router)
    for exc, code in ((NotFound, 404), (Conflict, 409), (ContractRejected, 409), (ChainError, 503)):
        app.add_exception_handler(
            exc, lambda _r, e, code=code: JSONResponse({"detail": str(e)}, status_code=code))


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="SealedPaper Blockchain Audit")
    install(app, build_service(settings or Settings.from_env()))
    return app
