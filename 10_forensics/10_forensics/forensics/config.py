"""Settings read from the environment."""
import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    storage_root: Path = Path("./var/forensics")
    max_upload_bytes: int = 25 * 1024 * 1024
    max_pages: int = 200
    max_image_pixels: int = 40_000_000
    min_confirmations: int = 12
    database_url: str = ""
    fingerprint_factory: str = ""   # "package.module:callable" (Account 8 adapter)
    blockchain_factory: str = ""    # "package.module:callable" (Account 9 adapter)
    auth_provider: str = ""         # "package.module:callable" (existing auth)
    web3_rpc_url: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        e = os.environ.get
        return cls(
            storage_root=Path(e("FORENSICS_STORAGE_ROOT", "./var/forensics")),
            max_upload_bytes=int(e("FORENSICS_MAX_UPLOAD_BYTES", str(25 * 1024 * 1024))),
            max_pages=int(e("FORENSICS_MAX_PAGES", "200")),
            max_image_pixels=int(e("FORENSICS_MAX_IMAGE_PIXELS", "40000000")),
            min_confirmations=int(e("FORENSICS_MIN_CONFIRMATIONS", "12")),
            database_url=e("FORENSICS_DATABASE_URL", ""),
            fingerprint_factory=e("FORENSICS_FINGERPRINT_FACTORY", ""),
            blockchain_factory=e("FORENSICS_BLOCKCHAIN_FACTORY", ""),
            auth_provider=e("FORENSICS_AUTH_PROVIDER", ""),
            web3_rpc_url=e("FORENSICS_WEB3_RPC_URL", ""),
        )
