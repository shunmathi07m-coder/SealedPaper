"""In-process hand-off from the PDF module (Account 6)."""
from .auth import Principal
from .schemas import EncryptionMetadata, SourceDocument
from .service import SecureService


def encrypt_handoff(service: SecureService, who: Principal, handoff) -> EncryptionMetadata:
    """`handoff` is Account 6's DocumentHandoff (.metadata and .pdf_bytes).

    Answer keys are refused: release rules here grant access to examination centres.
    """
    from .errors import InvalidInput
    meta = handoff.metadata
    if meta.kind != "question_paper":
        raise InvalidInput("Only question papers may enter centre release")
    source = SourceDocument(**{name: getattr(meta, name) for name in SourceDocument.model_fields})
    return service.encrypt(who, source, handoff.pdf_bytes)
