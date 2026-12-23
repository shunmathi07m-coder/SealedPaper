import base64

import pytest
from sqlalchemy import select, text

from sealedpaper_secure import crypto
from sealedpaper_secure.errors import (Conflict, IntegrityError_, InvalidInput, KeyUnavailable,
                                       Misconfigured)
from sealedpaper_secure.keys import LocalKeyProvider
from sealedpaper_secure.models import KeyMetadata
from sealedpaper_secure.schemas import Revocation

from conftest import HOUR, provider, source

CTX = {"id": "1"}


def test_round_trip_and_fresh_nonces(pdf):
    key = crypto.new_key()
    assert len(key) == 32
    blobs = [crypto.encrypt(pdf, key, CTX) for _ in range(200)]
    assert len({nonce for _, nonce in blobs}) == 200
    assert crypto.decrypt(blobs[0][0], key, CTX) == pdf and pdf[:200] not in blobs[0][0]


@pytest.mark.parametrize("position", [0, 5, 40, -1])  # magic, nonce, body, tag
def test_tampering_is_rejected(pdf, position):
    key = crypto.new_key()
    blob = bytearray(crypto.encrypt(pdf, key, CTX)[0])
    blob[position] ^= 1
    with pytest.raises(IntegrityError_):
        crypto.decrypt(bytes(blob), key, CTX)


def test_wrong_key_wrong_context_and_truncation(pdf):
    key = crypto.new_key()
    blob = crypto.encrypt(pdf, key, CTX)[0]
    for args in ((blob, crypto.new_key(), CTX), (blob, key, {"id": "2"}), (blob[:-1], key, CTX),
                 (b"SPE1", key, CTX)):
        with pytest.raises(IntegrityError_):
            crypto.decrypt(*args)


def test_encrypted_storage_holds_no_plaintext_or_keys(service, encrypted, pdf, session):
    files = list(service.settings.encrypted_dir.iterdir())
    assert [f.suffix for f in files] == [".spe"]
    blob = files[0].read_bytes()
    assert b"%PDF" not in blob and len(blob) == len(pdf) + 4 + 12 + 16
    wrapped = session.scalar(select(KeyMetadata.wrapped_key).where(
        KeyMetadata.key_id == encrypted.key_id))
    assert wrapped not in blob and len(wrapped) == 12 + 32 + 16


@pytest.mark.parametrize("bad", [b"not a pdf", b"%PDF-1.7 broken"])
def test_invalid_pdf_or_hash_is_refused(service, user, pdf, bad):
    with pytest.raises(InvalidInput):
        service.encrypt(user(), source(bad), bad)
    with pytest.raises(InvalidInput):
        service.encrypt(user(), source(pdf), pdf + b"x")


def test_same_document_cannot_be_encrypted_twice(service, user, encrypted, pdf):
    with pytest.raises(Conflict):
        service.encrypt(user(), source(pdf), pdf)
    assert len(list(service.settings.encrypted_dir.iterdir())) == 1


def test_master_key_configuration_is_strict():
    good = base64.b64encode(crypto.new_key()).decode()
    for keys, active, revoked in (("", "v1", ""), ("v1:short", "v1", ""), (f"v1:{good}", "v2", ""),
                                  (f"v1:{good}", "v1", "v1")):
        with pytest.raises(Misconfigured):
            LocalKeyProvider(keys, active, revoked)


def _download(service, user, clock, eid):
    clock.now += 2 * HOUR
    grant = service.authorise(user("officer"), eid)
    return service.download(user("officer"), grant.grant_id)[1]


def test_modified_file_is_detected_on_download(service, user, clock, approved):
    eid = approved()
    path = next(service.settings.encrypted_dir.iterdir())
    path.write_bytes(path.read_bytes()[:-1] + b"\x00\x01")
    with pytest.raises(IntegrityError_):
        _download(service, user, clock, eid)


def test_wrong_master_key_is_rejected(service, user, clock, approved, settings):
    eid = approved()
    other = base64.b64encode(crypto.new_key()).decode()
    service.keys = LocalKeyProvider(f"v1:{other}", "v1")
    with pytest.raises(IntegrityError_):
        _download(service, user, clock, eid)


def test_master_rotation_by_rewrap(service, user, clock, approved, settings, pdf):
    eid = approved()
    file_before = next(service.settings.encrypted_dir.iterdir()).read_bytes()
    second = "v2:" + base64.b64encode(crypto.new_key()).decode()
    both = f"{settings.master_keys.get_secret_value()},{second}"
    service.keys = LocalKeyProvider(both, "v2")
    assert service.rotate(user(), eid, "rewrap").key_version == 1
    assert next(service.settings.encrypted_dir.iterdir()).read_bytes() == file_before
    service.keys = LocalKeyProvider(second, "v2")  # old master key retired
    assert _download(service, user, clock, eid) == pdf


def test_rotation_by_reencryption(service, user, clock, approved, pdf, session):
    eid = approved()
    old = next(service.settings.encrypted_dir.iterdir())
    old_bytes = old.read_bytes()
    result = service.rotate(user(), eid, "reencrypt")
    new = next(service.settings.encrypted_dir.iterdir())
    assert result.key_version == 2 and not old.exists() and new.read_bytes() != old_bytes
    assert new.read_bytes()[4:16] != old_bytes[4:16]
    statuses = session.scalars(select(KeyMetadata.status).where(
        KeyMetadata.key_id == result.key_id).order_by(KeyMetadata.key_version)).all()
    assert statuses == ["retired", "active"]
    assert service.history(user(), eid)["rotations"][0].to_version == 2
    assert _download(service, user, clock, eid) == pdf


def test_key_revocation(service, user, clock, approved):
    eid = approved()
    service.revoke(user(), eid, Revocation(scope="key", reason="suspected compromise"))
    assert service.metadata(user(), eid).key_status == "revoked"
    with pytest.raises(KeyUnavailable):
        service.rotate(user(), eid, "reencrypt")
    with pytest.raises(Exception, match="revoked"):
        _download(service, user, clock, eid)


def test_revoked_master_version_blocks_access(service, user, clock, approved, settings):
    eid = approved()
    second = "v2:" + base64.b64encode(crypto.new_key()).decode()
    service.keys = LocalKeyProvider(f"{settings.master_keys.get_secret_value()},{second}", "v2", "v1")
    with pytest.raises(KeyUnavailable):
        _download(service, user, clock, eid)
