"""Upload validation and write-once evidence storage."""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import stat
import tempfile
import warnings
from contextlib import contextmanager
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import BinaryIO

from PIL import Image

from .config import Settings
from .domain import IntegrityError, ValidationError, check_uuid

TYPES = {
    ".pdf": ("application/pdf", (b"%PDF-",)),
    ".png": ("image/png", (b"\x89PNG\r\n\x1a\n",)),
    ".jpg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".jpeg": ("image/jpeg", (b"\xff\xd8\xff",)),
    ".tif": ("image/tiff", (b"II*\x00", b"MM\x00*")),
    ".tiff": ("image/tiff", (b"II*\x00", b"MM\x00*")),
}


def safe_display_name(filename: str) -> str:
    """Name kept for display only; it is never used to build a path."""
    name = PureWindowsPath(PurePosixPath(filename or "").name).name
    return "".join(c for c in name if c.isprintable() and c not in '<>:"/\\|?*')[:200] or "upload"


class EvidenceStore:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.root = Path(settings.storage_root).resolve()
        for sub in ("evidence", "reports", "tmp"):
            (self.root / sub).mkdir(parents=True, exist_ok=True, mode=0o700)

    def _evidence_path(self, evidence_id: str) -> Path:
        return self.root / "evidence" / check_uuid(evidence_id) / "original.bin"

    def report_path(self, report_id: str) -> Path:
        return self.root / "reports" / f"{check_uuid(report_id)}.pdf"

    def save(self, evidence_id: str, filename: str, stream: BinaryIO) -> dict:
        """Stream to a temp file, validate, then commit as a read-only original."""
        final = self._evidence_path(evidence_id)
        ext = Path(safe_display_name(filename)).suffix.lower()
        if ext not in TYPES:
            raise ValidationError("unsupported file type; use PDF, PNG, JPEG or TIFF")
        media_type, magics = TYPES[ext]
        fd, tmp = tempfile.mkstemp(dir=self.root / "tmp")
        try:
            digest, size = hashlib.sha256(), 0
            with os.fdopen(fd, "wb") as out:
                while chunk := stream.read(65536):
                    size += len(chunk)
                    if size > self.settings.max_upload_bytes:
                        raise ValidationError("file exceeds the size limit")
                    digest.update(chunk)
                    out.write(chunk)
            data = Path(tmp).read_bytes()
            if not data.startswith(magics):
                raise ValidationError("file content does not match its extension")
            if media_type != "application/pdf":
                self._check_image(data)
            final.parent.mkdir(mode=0o700)          # fails if the ID already exists
            os.replace(tmp, final)
            os.chmod(final, stat.S_IRUSR)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)
        return {"sha256": digest.hexdigest(), "size": size, "media_type": media_type, "extension": ext}

    def _check_image(self, data: bytes) -> None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data)) as im:
                    if im.width * im.height > self.settings.max_image_pixels:
                        raise ValidationError("image dimensions exceed the limit")
                    if getattr(im, "n_frames", 1) > self.settings.max_pages:
                        raise ValidationError("too many image frames")
                    im.verify()
        except ValidationError:
            raise
        except Exception as exc:
            raise ValidationError("image is corrupt or unsafe to decode") from exc

    def verify(self, evidence_id: str, expected_sha256: str) -> None:
        path = self._evidence_path(evidence_id)
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected_sha256:
            raise IntegrityError("preserved evidence is missing or its hash has changed")

    @contextmanager
    def working_copy(self, evidence_id: str, expected_sha256: str, extension: str):
        """Analysis and external modules only ever see a disposable copy."""
        self.verify(evidence_id, expected_sha256)
        if extension not in TYPES:
            raise ValidationError("unsupported file type")
        with tempfile.TemporaryDirectory(dir=self.root / "tmp") as d:
            copy = Path(d) / f"working{extension}"
            shutil.copyfile(self._evidence_path(evidence_id), copy)
            yield copy
        self.verify(evidence_id, expected_sha256)
