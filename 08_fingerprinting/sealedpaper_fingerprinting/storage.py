"""Server-named files only; originals and fingerprinted copies are kept apart and never overwritten."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

_NAME = re.compile(r"^[0-9a-f\-]{36,64}$")


class Storage:
    def __init__(self, root: Path):
        self.originals = Path(root) / "originals"
        self.copies = Path(root) / "copies"
        for d in (self.originals, self.copies):
            d.mkdir(parents=True, exist_ok=True, mode=0o700)

    @staticmethod
    def _write_once(path: Path, data: bytes) -> None:
        fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")  # created with mode 0600
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            try:
                os.link(tmp, path)  # atomic, fails if the destination exists
            except FileExistsError:
                if path.read_bytes() != data:
                    raise
        finally:
            os.unlink(tmp)

    def _path(self, folder: Path, name: str) -> Path:
        if not _NAME.match(name):
            raise ValueError("invalid storage name")
        return folder / f"{name}.pdf"

    def save_original(self, sha256: str, data: bytes) -> None:
        self._write_once(self._path(self.originals, sha256), data)

    def save_copy(self, fingerprint_id: str, data: bytes) -> None:
        self._write_once(self._path(self.copies, fingerprint_id), data)

    def read_copy(self, fingerprint_id: str) -> bytes:
        return self._path(self.copies, fingerprint_id).read_bytes()

    def delete_copy(self, fingerprint_id: str) -> None:
        self._path(self.copies, fingerprint_id).unlink(missing_ok=True)
