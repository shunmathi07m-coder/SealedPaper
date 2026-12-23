"""Workflow, persistence and policy. Every public method commits its own transaction."""
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import crypto, models as db
from .canonical import canonical_bytes, hash_json, normalise_snapshot
from .config import Settings
from .engine import DEFAULT_ENGINES, GenerationSeed, PaperEngine, ReferenceEngine
from .errors import Conflict, Forbidden, NotFound, VGError
from .interfaces import HostRepository, Principal
from .sources import IndependentRandomnessSource, describe
from .verification import (Failed, Missing, TrustAnchors, context_from_manifest, manifest_digest,
                           verify_bundle)

PROTOCOL = "sealedpaper-commit-reveal-hkdf-sha256-v1"
OPEN = ("AWAITING_CONTRIBUTION", "AWAITING_REVEAL", "READY")


def _id() -> str:
    return str(uuid.uuid4())


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


class VerifiableGenerationService:
    def __init__(self, session: Session, repo: HostRepository, settings: Settings, *,
                 engine: PaperEngine | None = None,
                 external_source: IndependentRandomnessSource | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.db, self.repo, self.settings, self.clock = session, repo, settings, clock
        self.engine = engine or ReferenceEngine()
        self.external = external_source

    # ---------- helpers ----------
    def _commit(self, message="record conflicts with an existing one (duplicate or concurrent request)"):
        try:
            self.db.commit()
        except IntegrityError as exc:
            self.db.rollback()
            raise Conflict(message, "duplicate") from exc

    @staticmethod
    def _authorise(principal: Principal, exam_id: str):
        if not principal.can_access_exam(exam_id):
            raise Forbidden("no access to this exam")

    def _seal(self, data: bytes, aad: str) -> bytes:
        return crypto.encrypt(self.settings.master_key, data, aad)

    def _open(self, blob: bytes, aad: str) -> bytes:
        return crypto.decrypt(self.settings.master_key, blob, aad)

    # ---------- commitments ----------
    def _commit_document(self, model, key_name: str, key: str, version: str, content: dict,
                         principal: Principal, **extra):
        content_hash = hash_json(content)
        existing = self.db.scalar(select(model).where(
            getattr(model, key_name) == key, model.version == version))
        if existing:
            if existing.content_hash != content_hash:
                raise Conflict("content changed after commitment; publish it as a new version",
                               "content_changed_after_commitment")
            return existing
        row_id = _id()
        row = model(id=row_id, version=version, content_hash=content_hash,
                    encrypted_content=self._seal(canonical_bytes(content), f"doc:{row_id}"),
                    created_by=principal.user_id, created_at=self.clock(), **{key_name: key}, **extra)
        self.db.add(row)
        self._commit()
        return row

    def commit_question_bank(self, principal, question_bank_id: str, version: str) -> db.BankCommitment:
        snapshot = self.repo.get_approved_snapshot(question_bank_id, version)
        if snapshot is None:
            raise NotFound("approved question bank snapshot not found")
        snapshot = normalise_snapshot(snapshot)
        if (snapshot.get("question_bank_id"), snapshot.get("version")) != (question_bank_id, version):
            raise VGError("snapshot id/version does not match the request")
        return self._commit_document(db.BankCommitment, "question_bank_id", question_bank_id,
                                     version, snapshot, principal)

    def commit_blueprint(self, principal, blueprint_id: str, version: str) -> db.BlueprintCommitment:
        bp = self.repo.get_blueprint(blueprint_id, version)
        if bp is None:
            raise NotFound("blueprint not found")
        if (bp.get("blueprint_id"), bp.get("version")) != (blueprint_id, version) or not bp.get("exam_id"):
            raise VGError("blueprint id/version mismatch or exam_id missing")
        self._authorise(principal, bp["exam_id"])
        return self._commit_document(db.BlueprintCommitment, "blueprint_id", blueprint_id, version,
                                     bp, principal, exam_id=bp["exam_id"])

    def _content(self, row) -> dict:
        return json.loads(self._open(row.encrypted_content, f"doc:{row.id}"))

    def _check_source_unchanged(self, bank: db.BankCommitment, bp: db.BlueprintCommitment):
        snapshot = self.repo.get_approved_snapshot(bank.question_bank_id, bank.version)
        blueprint = self.repo.get_blueprint(bp.blueprint_id, bp.version)
        if snapshot is None or hash_json(normalise_snapshot(snapshot)) != bank.content_hash:
            raise Conflict("question bank changed or was removed after commitment", "question_bank_modified")
        if blueprint is None or hash_json(blueprint) != bp.content_hash:
            raise Conflict("blueprint changed or was removed after commitment", "blueprint_modified")

    # ---------- randomness protocol ----------
    def publish_randomness_commitment(self, principal, *, exam_id: str, paper_id: str, generation_id: str,
                                      bank_commitment_id: str, blueprint_commitment_id: str,
                                      release_not_before: datetime) -> db.RandomnessSession:
        self._authorise(principal, exam_id)
        if release_not_before.tzinfo is None:
            raise VGError("release_not_before must include a timezone")
        bank = self.db.get(db.BankCommitment, bank_commitment_id)
        bp = self.db.get(db.BlueprintCommitment, blueprint_commitment_id)
        if not bank or not bp:
            raise NotFound("commit the question bank and blueprint first")
        if bp.exam_id != exam_id:
            raise VGError("blueprint belongs to a different exam")
        self._check_source_unchanged(bank, bp)

        prior = list(self.db.scalars(select(db.RandomnessSession).where(
            db.RandomnessSession.exam_id == exam_id).order_by(db.RandomnessSession.attempt_number)
            .with_for_update()))
        for s in prior:
            self._expire_if_due(s)
        if any(s.generation_id == generation_id and s.status != "FAILED" for s in prior):
            raise Conflict("this generation already has a live or completed session", "duplicate_generation")
        if any(s.paper_id == paper_id and s.status in OPEN for s in prior):
            raise Conflict("another session for this paper is still open", "session_open")
        failures = sum(s.paper_id == paper_id and s.status == "FAILED" for s in prior)
        if failures >= self.settings.max_failed_sessions_per_paper:
            self.db.commit()
            raise Conflict("too many failed sessions for this paper; investigate before continuing",
                           "attempt_limit")

        session_id, now, secret = _id(), self.clock(), crypto.new_secret()
        attempt = (prior[-1].attempt_number if prior else 0) + 1
        context = {
            "session_id": session_id, "attempt_number": attempt, "exam_id": exam_id,
            "paper_id": paper_id, "generation_id": generation_id,
            "question_bank_id": bank.question_bank_id, "question_bank_version": bank.version,
            "question_bank_hash": bank.content_hash, "blueprint_id": bp.blueprint_id,
            "blueprint_version": bp.version, "blueprint_hash": bp.content_hash,
            "generation_algorithm_version": self.engine.algorithm_version,
            "release_not_before": _iso(release_not_before),
            "external_source_id": self.external.source_id if self.external else None,
        }
        row = db.RandomnessSession(
            id=session_id, exam_id=exam_id, paper_id=paper_id, generation_id=generation_id,
            active_generation_id=generation_id, attempt_number=attempt,
            bank_commitment_id=bank.id, blueprint_commitment_id=bp.id, context=context,
            server_commitment=crypto.server_commitment(hash_json(context), secret),
            server_fingerprint=crypto.fingerprint(secret),
            encrypted_server_secret=self._seal(secret, f"server:{session_id}"),
            prior_sessions=[{"session_id": s.id, "paper_id": s.paper_id,
                             "generation_id": s.generation_id, "status": s.status} for s in prior],
            status="AWAITING_CONTRIBUTION", created_by=principal.user_id, created_at=now,
            commit_deadline=now + timedelta(seconds=self.settings.commit_timeout_seconds),
            release_not_before=release_not_before.astimezone(timezone.utc))
        self.db.add(row)
        self._commit()
        return row

    def _fail(self, s: db.RandomnessSession, reason: str):
        s.status, s.failure_reason, s.active_generation_id = "FAILED", reason, None

    def _expire_if_due(self, s: db.RandomnessSession) -> bool:
        now = self.clock()
        if s.status == "AWAITING_CONTRIBUTION" and now > s.commit_deadline:
            self._fail(s, "contribution commitment timeout")
        elif s.status == "AWAITING_REVEAL" and now > s.reveal_deadline:
            self._fail(s, "contribution reveal timeout")
        elif s.status == "READY" and now > s.reveal_deadline + timedelta(
                seconds=self.settings.reveal_timeout_seconds):
            self._fail(s, "seed derivation timeout")
        else:
            return False
        return True

    def expire_stale_sessions(self) -> int:
        """Run from the host scheduler. Sessions are also expired lazily on access."""
        rows = self.db.scalars(select(db.RandomnessSession).where(
            db.RandomnessSession.status.in_(OPEN)).with_for_update())
        count = sum(self._expire_if_due(s) for s in rows)
        self.db.commit()
        return count

    def get_session(self, principal, session_id: str) -> db.RandomnessSession:
        s = self.db.scalar(select(db.RandomnessSession).where(
            db.RandomnessSession.id == session_id).with_for_update())
        if not s:
            raise NotFound("randomness session not found")
        self._authorise(principal, s.exam_id)
        if self._expire_if_due(s):
            self.db.commit()
        return s

    def _require_status(self, s, status: str):
        if s.status != status:
            raise Conflict(f"session is {s.status}, expected {status}"
                           + (f" ({s.failure_reason})" if s.failure_reason else ""), "invalid_state")

    def _contribution(self, session_id: str) -> db.RandomnessContribution | None:
        return self.db.scalar(select(db.RandomnessContribution).where(
            db.RandomnessContribution.session_id == session_id))

    def submit_entropy_commitment(self, principal, session_id: str, commitment: str, signature: str):
        s = self.get_session(principal, session_id)
        self._require_status(s, "AWAITING_CONTRIBUTION")
        if principal.user_id == s.created_by:
            raise Forbidden("the contributor must be independent of the session creator")
        key = self.settings.contributor_keys.get(principal.user_id)
        if not key:
            raise Forbidden("no registered contributor public key")
        if not crypto.verify_signature(key, signature, crypto.contribution_message(
                s.id, principal.user_id, commitment)):
            raise VGError("invalid contribution signature", "invalid_signature")
        now = self.clock()
        row = db.RandomnessContribution(id=_id(), session_id=s.id, contributor_id=principal.user_id,
                                        commitment=commitment, signature=signature, submitted_at=now)
        self.db.add(row)
        s.status = "AWAITING_REVEAL"
        s.reveal_deadline = now + timedelta(seconds=self.settings.reveal_timeout_seconds)
        self._commit()
        return row

    def reveal_contribution(self, principal, session_id: str, entropy: bytes):
        s = self.get_session(principal, session_id)
        self._require_status(s, "AWAITING_REVEAL")
        c = self._contribution(s.id)
        if c.contributor_id != principal.user_id:
            raise Forbidden("only the original contributor can reveal")
        if not 32 <= len(entropy) <= 64 or crypto.contributor_commitment(
                s.id, c.contributor_id, entropy) != c.commitment:
            # Rejected without failing the session: a typo may be corrected before the deadline.
            raise VGError("reveal does not match the commitment", "invalid_reveal")
        c.encrypted_entropy = self._seal(entropy, f"contributor:{s.id}")
        c.entropy_fingerprint = crypto.fingerprint(entropy)
        c.revealed_at = self.clock()
        s.status = "READY"
        self._commit("this entropy was already used in another session")
        return s

    def _inputs(self, s: db.RandomnessSession):
        c = self._contribution(s.id)
        return (self._open(s.encrypted_server_secret, f"server:{s.id}"),
                self._open(c.encrypted_entropy, f"contributor:{s.id}"))

    def derive_seed(self, principal, session_id: str) -> db.SeedCommitment:
        s = self.get_session(principal, session_id)
        self._require_status(s, "READY")
        self._check_source_unchanged(self.db.get(db.BankCommitment, s.bank_commitment_id),
                                     self.db.get(db.BlueprintCommitment, s.blueprint_commitment_id))
        context_hash = hash_json(s.context)
        external = None
        wanted = s.context["external_source_id"]
        if wanted:
            if not self.external or self.external.source_id != wanted:
                raise Conflict("the external source fixed at publication is not configured", "source_mismatch")
            external = self.external.fetch(context_hash)
            if not self.external.verify(context_hash, external.value, external.proof):
                raise VGError("external randomness proof is invalid", "invalid_external_proof")
        server, contributor = self._inputs(s)
        seed = crypto.derive_seed(
            context_hash=context_hash, generation_id=s.generation_id, server_secret=server,
            contributor_entropy=contributor, external_entropy=external.value if external else None)
        fp = crypto.fingerprint(seed)
        if self.db.scalar(select(func.count()).select_from(db.SeedCommitment).where(
                db.SeedCommitment.seed_fingerprint == fp)):
            raise Conflict("duplicate generation seed detected", "duplicate_seed")
        row = db.SeedCommitment(
            seed_id=_id(), session_id=s.id, generation_id=s.generation_id,
            commitment=crypto.seed_commitment(s.generation_id, seed), seed_fingerprint=fp,
            external_value=external.value.hex() if external else None,
            external_proof=external.proof if external else None, derived_at=self.clock())
        self.db.add(row)
        s.status = "DERIVED"
        self._commit("duplicate generation seed detected")
        return row

    def _seed_row(self, generation_id: str) -> db.SeedCommitment:
        row = self.db.scalar(select(db.SeedCommitment).where(
            db.SeedCommitment.generation_id == generation_id))
        if not row:
            raise NotFound("no seed has been derived for this generation")
        return row

    def get_generation_seed(self, generation_id: str) -> GenerationSeed:
        """IN-PROCESS ONLY, for the paper-generation engine. Never expose over HTTP."""
        row = self._seed_row(generation_id)
        s = self.db.get(db.RandomnessSession, row.session_id)
        server, contributor = self._inputs(s)
        seed = crypto.derive_seed(
            context_hash=hash_json(s.context), generation_id=generation_id, server_secret=server,
            contributor_entropy=contributor,
            external_entropy=bytes.fromhex(row.external_value) if row.external_value else None)
        if crypto.seed_commitment(generation_id, seed) != row.commitment:
            raise Conflict("stored randomness no longer matches the seed commitment", "seed_mismatch")
        return GenerationSeed(row.seed_id, generation_id, seed)

    def generate_question_order(self, generation_id: str) -> list[str]:
        """Convenience for the engine: runs on the COMMITTED bank and blueprint."""
        seed = self.get_generation_seed(generation_id)
        s = self.db.get(db.RandomnessSession, self._seed_row(generation_id).session_id)
        return self.engine.generate(
            self._content(self.db.get(db.BankCommitment, s.bank_commitment_id)),
            self._content(self.db.get(db.BlueprintCommitment, s.blueprint_commitment_id)), seed)

    # ---------- manifests ----------
    def create_manifest(self, principal, generation_id: str) -> db.ProofManifest:
        record = self.repo.get_generation(generation_id)
        if record is None:
            raise NotFound("generation record not found")
        self._authorise(principal, record.exam_id)
        seed_row = self._seed_row(generation_id)
        s = self.db.get(db.RandomnessSession, seed_row.session_id)
        if (record.generation_id, record.exam_id, record.paper_id) != (generation_id, s.exam_id, s.paper_id):
            raise Conflict("generation record does not match the randomness session", "record_mismatch")
        if self.db.get(db.ProofManifest, generation_id):
            raise Conflict("a manifest already exists; manifests are immutable", "manifest_exists")
        self._check_source_unchanged(self.db.get(db.BankCommitment, s.bank_commitment_id),
                                     self.db.get(db.BlueprintCommitment, s.blueprint_commitment_id))
        if s.context["generation_algorithm_version"] != self.engine.algorithm_version:
            raise Conflict("engine version differs from the committed version", "engine_mismatch")
        order = self.generate_question_order(generation_id)
        if list(record.question_order) != order:
            raise VGError("stored paper was not produced by the committed inputs and seed",
                          "invalid_generation")
        c = self._contribution(s.id)
        x = s.context
        manifest = {
            "schema_version": 1,
            **{k: x[k] for k in (
                "paper_id", "generation_id", "exam_id", "question_bank_id", "question_bank_version",
                "question_bank_hash", "blueprint_id", "blueprint_version", "blueprint_hash",
                "generation_algorithm_version")},
            "randomness_protocol": PROTOCOL,
            "randomness_commitments": {
                "session_id": s.id, "attempt_number": s.attempt_number,
                "release_not_before": x["release_not_before"], "server": s.server_commitment,
                "contributor": {"contributor_id": c.contributor_id, "commitment": c.commitment,
                                "signature": c.signature},
                "prior_sessions": s.prior_sessions},
            "randomness_source": describe(self.external if x["external_source_id"] else None),
            "seed_id": seed_row.seed_id,
            "seed_commitment": seed_row.commitment,
            "selected_question_ids": sorted(order),
            "question_order": order,
            "generation_timestamp": _iso(seed_row.derived_at),
        }
        manifest["manifest_hash"] = manifest_digest(manifest)
        row = db.ProofManifest(
            generation_id=generation_id, paper_id=s.paper_id, exam_id=s.exam_id, session_id=s.id,
            manifest=manifest, manifest_hash=manifest["manifest_hash"],
            signature=self.settings.signing_key.sign(bytes.fromhex(manifest["manifest_hash"])).hex(),
            created_at=self.clock())
        self.db.add(row)
        self._commit()
        return row

    def _manifest_row(self, generation_id: str) -> db.ProofManifest:
        row = self.db.get(db.ProofManifest, generation_id)
        if not row:
            raise NotFound("proof manifest not found")
        return row

    def get_manifest(self, principal, generation_id: str) -> db.ProofManifest:
        row = self._manifest_row(generation_id)
        self._authorise(principal, row.exam_id)
        return row

    def public_manifest(self, generation_id: str) -> dict:
        """Before audit release, question IDs, order and participant identity are withheld."""
        row = self._manifest_row(generation_id)
        s = self.db.get(db.RandomnessSession, row.session_id)
        base = {"released": s.released_at is not None, "manifest_hash": row.manifest_hash,
                "manifest_signature": row.signature,
                "server_public_key": crypto.public_key_hex(self.settings.signing_key)}
        if s.released_at is None:
            m = row.manifest
            base["commitments"] = {
                k: m[k] for k in ("generation_id", "question_bank_hash", "blueprint_hash",
                                  "seed_commitment", "generation_timestamp")}
            base["commitments"]["server_randomness"] = m["randomness_commitments"]["server"]
        else:
            m = dict(row.manifest)
            rc = dict(m["randomness_commitments"])
            # Contributor identity is personal data; publish only the commitment. The full
            # hash-verifiable manifest is in the auditor bundle.
            rc["contributor"] = {"commitment": rc["contributor"]["commitment"]}
            m["randomness_commitments"] = rc
            base["redacted_manifest"] = m
        return base

    # ---------- audit ----------
    def release_for_audit(self, principal, session_id: str) -> db.RandomnessSession:
        s = self.get_session(principal, session_id)
        self._require_status(s, "DERIVED")
        if principal.user_id == s.created_by:
            raise Forbidden("audit release requires a second person")
        if self.clock() < s.release_not_before:
            raise Forbidden("audit release is not permitted before release_not_before")
        if s.released_at is None:
            s.released_by, s.released_at = principal.user_id, self.clock()
            self._commit()
        return s

    def _bundle(self, row: db.ProofManifest) -> dict:
        s = self.db.get(db.RandomnessSession, row.session_id)
        record = self.repo.get_generation(row.generation_id)
        bundle = {
            "manifest": row.manifest, "manifest_signature": row.signature,
            "question_bank": self._content(self.db.get(db.BankCommitment, s.bank_commitment_id)),
            "blueprint": self._content(self.db.get(db.BlueprintCommitment, s.blueprint_commitment_id)),
            "delivered_question_order": list(record.question_order) if record else None,
            "reveals": None,
        }
        if s.released_at is not None:
            server, contributor = self._inputs(s)
            seed_row = self._seed_row(row.generation_id)
            bundle["reveals"] = {
                "server_secret": server.hex(), "contributor_entropy": contributor.hex(),
                "external_value": seed_row.external_value, "external_proof": seed_row.external_proof}
        return bundle

    def audit_bundle(self, principal, generation_id: str) -> dict:
        row = self.get_manifest(principal, generation_id)
        bundle = self._bundle(row)
        if bundle["reveals"] is None:
            raise Forbidden("randomness has not been released for audit")
        return bundle

    def verify(self, principal, generation_id: str, expected_manifest_hash: str | None = None):
        row = self.get_manifest(principal, generation_id)
        s = self.db.get(db.RandomnessSession, row.session_id)
        bank = self.db.get(db.BankCommitment, s.bank_commitment_id)
        bp = self.db.get(db.BlueprintCommitment, s.blueprint_commitment_id)

        def source_unchanged():
            if self.repo.get_approved_snapshot(bank.question_bank_id, bank.version) is None \
                    or self.repo.get_blueprint(bp.blueprint_id, bp.version) is None:
                raise Missing("current bank or blueprint record is not available")
            try:
                self._check_source_unchanged(bank, bp)
            except Conflict as exc:
                raise Failed(exc.message) from exc

        def records_consistent():
            seed_row = self._seed_row(generation_id)
            c = self._contribution(s.id)
            rc = row.manifest["randomness_commitments"]
            if not (row.manifest_hash == row.manifest["manifest_hash"]
                    and seed_row.commitment == row.manifest["seed_commitment"]
                    and s.server_commitment == rc["server"]
                    and c.commitment == rc["contributor"]["commitment"]
                    and bank.content_hash == row.manifest["question_bank_hash"]
                    and bp.content_hash == row.manifest["blueprint_hash"]
                    and s.context == context_from_manifest(row.manifest)):
                raise Failed("stored records disagree with the manifest")

        engines = {**DEFAULT_ENGINES, self.engine.algorithm_version: self.engine}
        trust = TrustAnchors(
            crypto.public_key_hex(self.settings.signing_key), self.settings.contributor_keys,
            engines=engines,
            external_sources={self.external.source_id: self.external} if self.external else {},
            expected_manifest_hash=expected_manifest_hash)
        try:
            bundle = self._bundle(row)
        except Exception:
            bundle = {"manifest": row.manifest, "manifest_signature": row.signature}
        report = verify_bundle(bundle, trust, {
            "source_records_unchanged": source_unchanged,
            "stored_records_consistent": records_consistent})
        # Disclose every attempt for this paper, including ones made after this manifest.
        report["session_history"] = [
            {"session_id": x.id, "generation_id": x.generation_id, "status": x.status,
             "failure_reason": x.failure_reason}
            for x in self.db.scalars(select(db.RandomnessSession).where(
                db.RandomnessSession.exam_id == row.exam_id,
                db.RandomnessSession.paper_id == row.paper_id)
                .order_by(db.RandomnessSession.attempt_number))]
        report_row = db.VerificationReport(
            id=_id(), generation_id=generation_id, exam_id=row.exam_id, status=report["status"],
            report=report, created_by=principal.user_id, created_at=self.clock())
        self.db.add(report_row)
        self._commit()
        return report_row

    def get_report(self, principal, report_id: str) -> db.VerificationReport:
        row = self.db.get(db.VerificationReport, report_id)
        if not row:
            raise NotFound("verification report not found")
        self._authorise(principal, row.exam_id)
        return row
