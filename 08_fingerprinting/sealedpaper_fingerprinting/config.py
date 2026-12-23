"""Settings read from the environment. Secrets are never logged or returned."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    secret: bytes = field(repr=False)
    storage_dir: Path
    max_upload_bytes: int = 25 * 1024 * 1024
    max_pages: int = 200
    max_raster_pages: int = 3

    def __post_init__(self) -> None:
        if len(self.secret) < 32:
            raise ValueError("FINGERPRINT_SECRET must be at least 32 bytes")

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            secret=os.environ.get("FINGERPRINT_SECRET", "").encode(),
            storage_dir=Path(os.environ.get("FINGERPRINT_STORAGE_DIR", "./fp_storage")),
            max_upload_bytes=int(os.environ.get("FINGERPRINT_MAX_UPLOAD_BYTES", 25 * 1024 * 1024)),
            max_pages=int(os.environ.get("FINGERPRINT_MAX_PAGES", 200)),
            max_raster_pages=int(os.environ.get("FINGERPRINT_MAX_RASTER_PAGES", 3)),
        )
