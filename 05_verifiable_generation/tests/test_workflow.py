import copy
import secrets

import pytest
from helpers import Harness
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from sealedpaper_vg import crypto
from sealedpaper_vg.errors import Conflict, Forbidden, Unavailable, VGError
from sealedpaper_vg.sources import ExternalRandomness, UnconfiguredVRFSource
from sealedpaper_vg.verification import TrustAnchors, manifest_digest, verify_bundle


def anchors(h, **kw):
    return TrustAnchors(crypto.public_key_hex(h.settings.signing_key), h.settings.contributor_keys, **kw)


def released_bundle(h):
    h.full_run()
    h.release()
    return h.svc.audit_bundle(h.auditor, "GEN-1")


def test_valid_commit_reveal_manifest_and_verification(h):
    row = h.full_run()
    m = row.manifest
    assert m["manifest_hash"] == manifest_digest(m)
    assert m["selected_question_ids"] == sorted(m["question_order"]) and len(m["question_order"]) == 9
    assert m["randomness_source"]["is_independent_public_vrf"] is False
    seed = h.svc.get_generation_seed("GEN-1").seed.hex()
    assert seed not in str(m) and "Synthetic placeholder" not in str(m)
    h.release()
    report = h.svc.verify(h.auditor, "GEN-1").report
    assert report["status"] == "VERIFIED", report["explanations"]
    assert h.svc.get_report(h.auditor, h.svc.verify(h.auditor, "GEN-1", row.manifest_hash).id).status == "VERIFIED"


def test_verification_before_release_is_incomplete(h):
    h.full_run()
    report = h.svc.verify(h.auditor, "GEN-1").report
    assert report["status"] == "INCOMPLETE" and not report["verified"]
    with pytest.raises(Forbidden):
        h.svc.audit_bundle(h.auditor, "GEN-1")


def test_public_manifest_hides_selection_until_release(h):
    h.full_run()
    assert "Q0" not in str(h.svc.public_manifest("GEN-1"))
    h.release()
    public = h.svc.public_manifest("GEN-1")
    assert public["redacted_manifest"]["question_order"]
    assert "contributor_id" not in str(public)


def test_release_needs_second_person_and_time(h):
    h.full_run()
    with pytest.raises(Forbidden):
        h.svc.release_for_audit(h.auditor, h.session_row.id)
    h.clock.advance(days=2)
    with pytest.raises(Forbidden):
        h.svc.release_for_audit(h.creator, h.session_row.id)


@pytest.mark.parametrize("what", ["bank", "blueprint"])
def test_modification_after_commitment_detected(h, what):
    h.full_run()
    h.release()
    if what == "bank":
        h.repo.snapshots[("QB-DEMO", "1")]["questions"][0]["text"] = "swapped"
    else:
        h.repo.blueprints[("BP-DEMO", "1")]["sections"][0]["count"] = 1
    with pytest.raises(Conflict) as error:
        h.commitments()
    assert error.value.code == "content_changed_after_commitment"
    report = h.svc.verify(h.auditor, "GEN-1").report
    assert report["status"] == "FAILED" and "source_records_unchanged" in report["failed_checks"]


def test_bank_modified_between_publish_and_derive(h):
    s = h.publish()
    h.svc.reveal_contribution(h.contributor, s.id, h.contribute(s.id))
    h.repo.snapshots[("QB-DEMO", "1")]["questions"].pop()
    with pytest.raises(Conflict):
        h.svc.derive_seed(h.creator, s.id)


def test_invalid_reveal_and_signature_rejected(h):
    s = h.publish()
    with pytest.raises(VGError):
        h.svc.submit_entropy_commitment(h.contributor, s.id, "a" * 64, "b" * 128)
    entropy = h.contribute(s.id)
    with pytest.raises(VGError) as error:
        h.svc.reveal_contribution(h.contributor, s.id, secrets.token_bytes(32))
    assert error.value.code == "invalid_reveal"
    with pytest.raises(Forbidden):
        h.svc.reveal_contribution(h.auditor, s.id, entropy)
    assert h.svc.reveal_contribution(h.contributor, s.id, entropy).status == "READY"


def test_commitment_cannot_be_replaced(h):
    s = h.publish()
    h.contribute(s.id)
    with pytest.raises(Conflict):
        h.contribute(s.id)


def test_creator_cannot_contribute(h):
    s = h.publish()
    h.settings.contributor_keys["controller"] = h.settings.contributor_keys["contributor"]
    with pytest.raises(Forbidden):
        h.svc.submit_entropy_commitment(h.creator, s.id, "a" * 64, "b" * 128)


@pytest.mark.parametrize("stage", ["commit", "reveal"])
def test_timeout_fails_session_permanently_and_is_disclosed(h, stage):
    s = h.publish()
    entropy = h.contribute(s.id) if stage == "reveal" else None
    h.clock.advance(hours=2)
    with pytest.raises(Conflict):
        if stage == "reveal":
            h.svc.reveal_contribution(h.contributor, s.id, entropy)
        else:
            h.contribute(s.id)
    assert h.svc.get_session(h.creator, s.id).status == "FAILED"
    with pytest.raises(Conflict):
        h.svc.derive_seed(h.creator, s.id)
    h.derived()
    h.record()
    prior = h.svc.create_manifest(h.creator, "GEN-1").manifest["randomness_commitments"]["prior_sessions"]
    assert prior == [{"session_id": s.id, "paper_id": "PAPER-1", "generation_id": "GEN-1",
                      "status": "FAILED"}]


def test_attempt_limit_applies_across_generation_ids(h):
    for n in range(3):
        h.publish(f"GEN-{n}")
        h.clock.advance(hours=2)
        assert h.svc.expire_stale_sessions() == 1
    with pytest.raises(Conflict) as error:
        h.publish("GEN-9")
    assert error.value.code == "attempt_limit"


def test_parallel_and_duplicate_sessions_rejected(h):
    h.publish()
    with pytest.raises(Conflict):
        h.publish("GEN-1")
    with pytest.raises(Conflict):
        h.publish("GEN-2")


def test_entropy_reuse_rejected(h):
    s1 = h.publish()
    entropy = h.contribute(s1.id)
    h.svc.reveal_contribution(h.contributor, s1.id, entropy)
    s2 = h.publish("GEN-2", "PAPER-2")
    h.contribute(s2.id, entropy)
    with pytest.raises(Conflict):
        h.svc.reveal_contribution(h.contributor, s2.id, entropy)


def test_server_secret_reuse_rejected(h, monkeypatch):
    monkeypatch.setattr(crypto, "new_secret", lambda: b"\x05" * 32)
    h.publish()
    with pytest.raises(Conflict):
        h.publish("GEN-2", "PAPER-2")


def test_duplicate_seed_detected(h, monkeypatch):
    monkeypatch.setattr(crypto, "derive_seed", lambda **_: b"\x09" * 32)
    h.derived()
    with pytest.raises(Conflict) as error:
        h.derived("GEN-2", "PAPER-2")
    assert error.value.code == "duplicate_seed"


def test_distinct_generations_have_distinct_seeds(h):
    h.derived()
    h.derived("GEN-2", "PAPER-2")
    assert h.svc.get_generation_seed("GEN-1").seed != h.svc.get_generation_seed("GEN-2").seed


def test_invalid_generation_rejected(h):
    h.derived()
    order = h.svc.generate_question_order("GEN-1")
    h.record(order=order[::-1])
    with pytest.raises(VGError) as error:
        h.svc.create_manifest(h.creator, "GEN-1")
    assert error.value.code == "invalid_generation"


def test_delivered_paper_changed_later(h):
    h.full_run()
    h.release()
    h.record(order=h.svc.generate_question_order("GEN-1")[::-1])
    report = h.svc.verify(h.auditor, "GEN-1").report
    assert report["status"] == "FAILED" and "delivered_paper" in report["failed_checks"]


def test_missing_delivered_paper_is_incomplete(h):
    h.full_run()
    h.release()
    h.repo.generations.clear()
    assert h.svc.verify(h.auditor, "GEN-1").status == "INCOMPLETE"


@pytest.mark.parametrize("field,value", [
    ("question_order", ["Q001"]), ("paper_id", "OTHER"), ("question_bank_hash", "0" * 64),
    ("seed_commitment", "0" * 64), ("generation_algorithm_version", "other"),
])
def test_tampering_detected_even_when_hash_recomputed(h, field, value):
    bundle = released_bundle(h)
    bad = copy.deepcopy(bundle)
    bad["manifest"][field] = value
    assert "manifest_hash" in verify_bundle(bad, anchors(h))["failed_checks"]
    bad["manifest"]["manifest_hash"] = manifest_digest(bad["manifest"])
    report = verify_bundle(bad, anchors(h))
    assert report["status"] == "FAILED" and "manifest_signature" in report["failed_checks"]


@pytest.mark.parametrize("key", ["manifest", "manifest_signature", "question_bank", "blueprint",
                                 "reveals", "delivered_question_order"])
def test_missing_evidence_never_verifies(h, key):
    bundle = released_bundle(h)
    assert verify_bundle(bundle, anchors(h))["status"] == "VERIFIED"
    del bundle[key]
    assert verify_bundle(bundle, anchors(h))["status"] != "VERIFIED"


def test_wrong_reveal_and_anchor_fail_offline(h):
    bundle = released_bundle(h)
    assert verify_bundle(bundle, anchors(h, expected_manifest_hash="0" * 64))["status"] == "FAILED"
    bundle["reveals"]["server_secret"] = "00" * 32
    assert "server_randomness_reveal" in verify_bundle(bundle, anchors(h))["failed_checks"]


class FakeBeacon:
    """TEST ONLY: stands in for a public VRF to exercise the adapter."""
    source_id, is_independent_public_vrf, limitations = "fake-beacon", False, ["test double"]

    def fetch(self, request_id):
        return ExternalRandomness(bytes.fromhex(crypto.fingerprint(request_id.encode())), "ok")

    def verify(self, request_id, value, proof):
        return proof == "ok" and value == self.fetch(request_id).value


def test_external_source_adapter(db_session):
    h = Harness(db_session, external_source=FakeBeacon())
    bundle = released_bundle(h)
    assert verify_bundle(bundle, anchors(h, external_sources={"fake-beacon": FakeBeacon()}))["status"] == "VERIFIED"
    assert verify_bundle(bundle, anchors(h))["status"] == "INCOMPLETE"


def test_unconfigured_vrf_fails_closed(db_session):
    h = Harness(db_session, external_source=UnconfiguredVRFSource())
    s = h.publish()
    h.svc.reveal_contribution(h.contributor, s.id, h.contribute(s.id))
    with pytest.raises(Unavailable):
        h.svc.derive_seed(h.creator, s.id)


@pytest.mark.parametrize("statement", [
    "UPDATE vg_randomness_sessions SET server_commitment = 'x'",
    "UPDATE vg_randomness_sessions SET status = 'READY'",
    "UPDATE vg_proof_manifests SET manifest_hash = 'x'",
    "DELETE FROM vg_seed_commitments",
    "UPDATE vg_randomness_contributions SET commitment = 'x'",
    "TRUNCATE vg_verification_reports",
])
def test_database_blocks_modification(h, statement):
    if h.db.get_bind().dialect.name != "postgresql":
        pytest.skip("triggers are PostgreSQL-only")
    h.full_run()
    h.svc.verify(h.auditor, "GEN-1")
    with pytest.raises(DBAPIError):
        h.db.execute(text(statement))
    h.db.rollback()


def test_stuck_ready_session_times_out_and_unblocks_paper(h):
    s = h.publish()
    h.svc.reveal_contribution(h.contributor, s.id, h.contribute(s.id))
    h.clock.advance(hours=3)
    assert h.svc.get_session(h.creator, s.id).failure_reason == "seed derivation timeout"
    h.publish("GEN-2")
