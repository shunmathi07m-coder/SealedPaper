from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .api import router
from .errors import SecureError


def install(app: FastAPI) -> FastAPI:
    app.include_router(router)

    @app.exception_handler(SecureError)
    def handle(_: Request, exc: SecureError):
        return JSONResponse({"detail": str(exc)}, status_code=exc.status_code)

    return app


app = install(FastAPI(title="SealedPaper Encryption and Controlled Release", version="1.0.0"))
