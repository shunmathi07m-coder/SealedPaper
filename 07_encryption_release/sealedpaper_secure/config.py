"""Settings from SEALEDPAPER_* environment variables (or .env)."""
from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SEALEDPAPER_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://sealedpaper:change-me@localhost:5432/sealedpaper"
    encrypted_dir: Path = Path("var/encrypted")

    # Local development key provider: "v1:<base64 32 bytes>,v2:<base64 32 bytes>"
    master_keys: SecretStr = SecretStr("")
    active_master_version: str = "v1"
    revoked_master_versions: str = ""

    jwt_secret: SecretStr = SecretStr("")
    jwt_audience: str = "sealedpaper-secure"
    jwt_issuer: str = "sealedpaper-auth"

    min_approvals: int = Field(2, ge=1, le=20)
    separation_of_duties: bool = True  # encryptor and requester cannot approve
    grant_ttl_seconds: int = Field(300, ge=30, le=3600)
    max_pdf_bytes: int = Field(25_000_000, ge=1000)


@lru_cache
def get_settings() -> Settings:
    return Settings()
