"""Integration example: Account 6 document -> encryption. Requires both packages on PYTHONPATH."""
from sealedpaper_secure.integration import encrypt_handoff


def encrypt_generated_paper(pdf_service, secure_service, pdf_principal, secure_principal, document_id):
    handoff = pdf_service.handoff(pdf_principal, document_id)  # verified bytes and metadata
    return encrypt_handoff(secure_service, secure_principal, handoff)
