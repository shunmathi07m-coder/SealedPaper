"""Module settings, read from environment variables (and an optional .env file)."""
import os
from pathlib import Path


def _load_dotenv() -> None:
    path = Path(".env")
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()


def database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError("DATABASE_URL is not set (see .env.example)")
    return url


def dev_auth_enabled() -> bool:
    return os.getenv("QB_DEV_AUTH", "false").lower() == "true"


MAX_IMPORT_BYTES = int(os.getenv("QB_MAX_IMPORT_BYTES", 5 * 1024 * 1024))
MAX_IMPORT_ROWS = int(os.getenv("QB_MAX_IMPORT_ROWS", 2000))
IMPORT_TTL_HOURS = int(os.getenv("QB_IMPORT_TTL_HOURS", 24))
