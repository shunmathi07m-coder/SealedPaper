"""All rules live here; the API is a thin layer over this class."""
import datetime as dt
import io
import logging
import os
import uuid
from functools import wraps
from pathlib import Path

from pypdf import PdfReader
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import auth, crypto
from .auth import Principal
from .config import Settings
from .errors import (Conflict, Forbidden, IntegrityError_, InvalidInput, KeyUnavailable, NotFound,
                     SecureError, TooLarge)
from .keys import KeyProvider
from .models import (AccessRequest, AccessRevocation, AuditEvent, EncryptionRecord, KeyMetadata,
                     KeyRotation, ReleaseApproval, ReleasePolicy)
from .schemas import (ApprovalOut, Decision, EncryptionMetadata, ReleaseConfig, ReleaseStatus,
                      Revocation, SourceDocument)

log = logging.getLogger("sealedpaper.secure")


def utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def audited(action: str, permission: str):
    """Check permission, run atomically, and record refusals and failures."""
    def decorate(fn):
        @wraps(fn)
        def wrapper(self, who: Principal, *args, **kwargs):
            # The id is only logged; each method still resolves it within the institution.
            ref = args[0] if args and isinstance(args[0], str) and len(args[0]) <= 36 else None
            target = None if action == "download" else ref  # download takes a grant id
            note = f"grant={ref}; " if action == "download" else ""
            try:
                if permission not in who.permissions:
                    raise Forbidden("Insufficient permission")
                result = fn(self, who, *args, **kwargs)
                self.session.commit()
                return result
            except SecureError as exc:
                self.session.rollback()
                outcome = "denied" if isinstance(exc, (Forbidden, NotFound)) else "failed"
                self._audit(who, action, outcome, target, note + str(exc))
                self.session.commit()
                raise
            except Exception as exc:
                self.session.rollback()
                log.error("%s failed: %s", action, type(exc).__name__)  # no values: may be secret
                self._audit(who, action, "failed", target, note + type(exc).__name__)
                self.session.commit()
                raise
        return wrapper
    return decorate


class SecureService:
    def __init__(self, session: Session, settings: Settings, keys: KeyProvider, clock=utcnow):
        self.session, self.settings, self.keys, self.clock = session, settings, keys, clock

    # -- helpers -------------------------------------------------------------
    def _audit(self, who, action, outcome="success", encryption_id=None, detail=None):
        self.session.add(AuditEvent(
            timestamp=self.clock(), institution_id=who.institution_id, user_id=who.user_id,
            role_id=who.role_id, centre_id=who.centre_id, encryption_id=encryption_id,
            action=action, outcome=outcome, detail=detail and detail[:500]))

    def _record(self, who: Principal, encryption_id: str, lock: bool = False) -> EncryptionRecord:
        """Fetch within the caller's institution. `lock` serialises state changes per document."""
        query = select(EncryptionRecord).where(
            EncryptionRecord.encryption_id == encryption_id,
            EncryptionRecord.institution_id == who.institution_id)
        if lock:
            query = query.with_for_update()
        record = self.session.scalar(query.execution_options(populate_existing=True))
        if record is None:
            raise NotFound("Encrypted document not found")
        return record

    def _policy(self, record) -> ReleasePolicy | None:
        return self.session.get(ReleasePolicy, record.encryption_id, populate_existing=True)

    def _key(self, record) -> KeyMetadata:
        return self.session.get(KeyMetadata, (record.key_id, record.key_version), populate_existing=True)

    @staticmethod
    def _key_context(record, version: int) -> dict:
        return {"encryption_id": record.encryption_id, "key_id": record.key_id, "key_version": version}

    @staticmethod
    def _file_context(record, version: int) -> dict:
        return {name: getattr(record, name) for name in (
            "encryption_id", "institution_id", "document_id", "paper_id", "exam_id",
            "generation_id", "key_id", "plaintext_hash")} | {"key_version": version}

    def _path(self, name: str) -> Path:
        return self.settings.encrypted_dir / name

    def _write(self, name: str, blob: bytes) -> None:
        self.settings.encrypted_dir.mkdir(parents=True, exist_ok=True)
        temp = self._path(name + ".tmp")  # holds ciphertext only
        with open(temp, "xb") as handle:
            handle.write(blob)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, self._path(name))

    def _open(self, who, record, purpose: str) -> bytes:
        """Decrypt into memory and verify. Never writes plaintext to disk."""
        key_row = self._key(record)
        if key_row.status != "active":
            raise KeyUnavailable("The key for this document has been revoked")
        if key_row.provider != self.keys.name:
            raise KeyUnavailable("The key provider for this document is not configured")
        try:
            blob = self._path(record.storage_name).read_bytes()
        except FileNotFoundError:
            raise IntegrityError_("Encrypted file is missing") from None
        if crypto.sha256(blob) != record.ciphertext_hash:
            raise IntegrityError_("Encrypted file has been modified")
        key = self.keys.unwrap(key_row.wrapped_key, key_row.master_version,
                               self._key_context(record, record.key_version))
        self._audit(who, "key_access", "success", record.encryption_id,
                    f"{purpose}; key={record.key_id} v{record.key_version}")
        plaintext = crypto.decrypt(blob, key, self._file_context(record, record.key_version))
        if crypto.sha256(plaintext) != record.plaintext_hash:
            raise IntegrityError_("Decrypted document failed verification")
        return plaintext

    def _metadata(self, record) -> EncryptionMetadata:
        fields = {n: getattr(record, n) for n in EncryptionMetadata.model_fields
                  if hasattr(record, n)}
        return EncryptionMetadata(key_status=self._key(record).status, **fields)

    # -- encryption ---------------------------------------------------------
    def _check_pdf(self, pdf: bytes, expected_hash: str) -> None:
        if len(pdf) > self.settings.max_pdf_bytes:
            raise TooLarge("PDF exceeds the size limit")
        if crypto.sha256(pdf) != expected_hash:
            raise InvalidInput("SHA-256 does not match the supplied document")
        if not pdf.startswith(b"%PDF-"):
            raise InvalidInput("Not a PDF document")
        try:
            reader = PdfReader(io.BytesIO(pdf), strict=False)
            if reader.is_encrypted or len(reader.pages) < 1:
                raise ValueError
        except Exception:
            raise InvalidInput("The PDF cannot be read") from None

    @audited("encrypt", auth.ENCRYPT)
    def encrypt(self, who: Principal, source: SourceDocument, pdf: bytes) -> EncryptionMetadata:
        self._check_pdf(pdf, source.document_hash)
        record = EncryptionRecord(
            encryption_id=str(uuid.uuid4()), institution_id=who.institution_id,
            document_id=source.document_id, paper_id=source.paper_id, exam_id=source.exam_id,
            generation_id=source.generation_id, key_id=str(uuid.uuid4()), key_version=1,
            plaintext_hash=source.document_hash, size_bytes=len(pdf), created_by=who.user_id,
            created_at=self.clock())
        key, wrapped, master = self.keys.generate_data_key(self._key_context(record, 1))
        blob, nonce = crypto.encrypt(pdf, key, self._file_context(record, 1))
        record.nonce, record.ciphertext_hash = nonce, crypto.sha256(blob)
        record.storage_name = f"{record.encryption_id}-v1.spe"
        try:
            self.session.add(record)
            self.session.flush()
        except IntegrityError:
            raise Conflict("This document is already encrypted") from None
        self.session.add(KeyMetadata(
            key_id=record.key_id, key_version=1, encryption_id=record.encryption_id,
            provider=self.keys.name, master_version=master, wrapped_key=wrapped, status="active",
            created_at=self.clock()))
        self._audit(who, "encrypt", "success", record.encryption_id, f"key={record.key_id} v1")
        self.session.flush()
        self._write(record.storage_name, blob)
        try:
            self.session.commit()
        except Exception:
            self._path(record.storage_name).unlink(missing_ok=True)
            raise
        return self._metadata(record)

    @audited("read_metadata", auth.READ)
    def metadata(self, who, encryption_id: str) -> EncryptionMetadata:
        return self._metadata(self._record(who, encryption_id))

    # -- release policy and approvals ---------------------------------------
    def _approvals(self, encryption_id, version=None):
        query = select(ReleaseApproval).where(ReleaseApproval.encryption_id == encryption_id)
        if version is not None:
            query = query.where(ReleaseApproval.policy_version == version)
        return list(self.session.scalars(query.order_by(ReleaseApproval.id)))

    def _status_of(self, policy: ReleasePolicy | None) -> str:
        if policy is None:
            return "unconfigured"
        if policy.state in ("revoked", "rejected"):
            return policy.state
        now = self.clock()
        if now >= policy.expiry_time:
            return "expired"
        if policy.state != "approved":
            return policy.state
        time_ok = policy.release_time is None or now >= policy.release_time
        triggered = policy.mode == "scheduled" or policy.released_at is not None
        return "released" if time_ok and triggered else "approved"

    def _status(self, record) -> ReleaseStatus:
        policy = self._policy(record)
        result = ReleaseStatus(
            encryption_id=record.encryption_id, paper_id=record.paper_id, exam_id=record.exam_id,
            generation_id=record.generation_id, key_id=record.key_id, status=self._status_of(policy),
            history=[ApprovalOut.model_validate(a) for a in self._approvals(record.encryption_id)])
        if policy:
            for name in ("policy_version", "mode", "release_time", "expiry_time", "centre_ids",
                         "required_approvals"):
                setattr(result, name, getattr(policy, name))
            result.approvals_received = sum(
                a.approved for a in result.history if a.policy_version == policy.policy_version)
        return result

    @audited("configure_release", auth.CONFIGURE)
    def configure(self, who, encryption_id: str, config: ReleaseConfig) -> ReleaseStatus:
        record = self._record(who, encryption_id, lock=True)
        policy = self._policy(record)
        if policy and policy.state == "revoked":
            raise Conflict("A revoked paper cannot be reconfigured")
        required = config.required_approvals or self.settings.min_approvals
        if required < self.settings.min_approvals:
            raise InvalidInput(f"At least {self.settings.min_approvals} approvals are required")
        if config.expiry_time <= self.clock():
            raise InvalidInput("expiry_time is in the past")
        if policy is None:
            policy = ReleasePolicy(encryption_id=encryption_id, policy_version=0)
            self.session.add(policy)
        # Any change starts a new version, so earlier approvals no longer count.
        policy.policy_version += 1
        policy.mode, policy.release_time = config.mode, config.release_time
        policy.expiry_time, policy.centre_ids = config.expiry_time, config.centre_ids
        policy.required_approvals, policy.state = required, "draft"
        policy.requested_by = policy.released_at = None
        policy.updated_at = self.clock()
        self._audit(who, "configure_release", "success", encryption_id,
                    f"version={policy.policy_version} mode={config.mode} required={required}")
        self.session.flush()
        return self._status(record)

    def _current_policy(self, record, version: int, state: str) -> ReleasePolicy:
        policy = self._policy(record)
        if policy is None or policy.policy_version != version:
            raise Conflict("The release policy has changed; review it again")
        if policy.state != state or self._status_of(policy) == "expired":
            raise Conflict(f"Release is {self._status_of(policy)}, not {state}")
        return policy

    @audited("request_approval", auth.REQUEST)
    def request_approval(self, who, encryption_id: str, version: int) -> ReleaseStatus:
        record = self._record(who, encryption_id, lock=True)
        policy = self._current_policy(record, version, "draft")
        policy.state, policy.requested_by, policy.updated_at = "pending", who.user_id, self.clock()
        self._audit(who, "request_approval", "success", encryption_id, f"version={version}")
        self.session.flush()
        return self._status(record)

    @audited("decide_release", auth.APPROVE)
    def decide(self, who, encryption_id: str, decision: Decision) -> ReleaseStatus:
        record = self._record(who, encryption_id, lock=True)
        previous = self._approvals(encryption_id, decision.policy_version)
        if any(a.user_id == who.user_id for a in previous):
            raise Conflict("You have already recorded a decision")
        policy = self._current_policy(record, decision.policy_version, "pending")
        if self.settings.separation_of_duties and who.user_id in (record.created_by, policy.requested_by):
            raise Forbidden("The encryptor and requester cannot approve this release")
        self.session.add(ReleaseApproval(
            encryption_id=encryption_id, policy_version=policy.policy_version, user_id=who.user_id,
            role_id=who.role_id, approved=decision.approve, comment=decision.comment,
            decided_at=self.clock()))
        if not decision.approve:
            policy.state = "rejected"
        elif sum(a.approved for a in previous) + 1 >= policy.required_approvals:
            policy.state = "approved"
        policy.updated_at = self.clock()
        self._audit(who, "decide_release", "success", encryption_id,
                    f"{'approve' if decision.approve else 'reject'} -> {policy.state}")
        self.session.flush()
        return self._status(record)

    @audited("manual_release", auth.MANUAL)
    def manual_release(self, who, encryption_id: str) -> ReleaseStatus:
        record = self._record(who, encryption_id, lock=True)
        policy = self._policy(record)
        if policy is None or policy.mode != "manual":
            raise Conflict("This paper is not configured for manual release")
        if self._status_of(policy) != "approved":
            raise Conflict(f"Cannot release: status is {self._status_of(policy)}")
        if policy.release_time and self.clock() < policy.release_time:
            raise Conflict("The earliest release time has not been reached")
        policy.released_at = policy.updated_at = self.clock()
        self._audit(who, "manual_release", "success", encryption_id)
        self.session.flush()
        return self._status(record)

    @audited("release_status", auth.READ)
    def status(self, who, encryption_id: str) -> ReleaseStatus:
        return self._status(self._record(who, encryption_id))

    # -- access --------------------------------------------------------------
    def _check_access(self, who, record) -> ReleasePolicy:
        policy = self._policy(record)
        status = self._status_of(policy)
        if status != "released":
            raise Forbidden(f"Paper is not available (status: {status})")
        if not who.centre_id or who.centre_id not in policy.centre_ids:
            raise Forbidden("Your centre is not permitted to access this paper")
        for r in self.session.scalars(select(AccessRevocation).where(
                AccessRevocation.encryption_id == record.encryption_id)):
            if (r.scope == "paper" or (r.scope == "centre" and r.target == who.centre_id)
                    or (r.scope == "user" and r.target == who.user_id)):
                raise Forbidden("Access has been revoked")
        if self._key(record).status != "active":
            raise Forbidden("The key for this document has been revoked")
        return policy

    @audited("authorise_access", auth.ACCESS)
    def authorise(self, who, encryption_id: str) -> AccessRequest:
        record = self._record(who, encryption_id, lock=True)
        policy = self._check_access(who, record)
        now = self.clock()
        grant = AccessRequest(
            grant_id=str(uuid.uuid4()), encryption_id=encryption_id,
            policy_version=policy.policy_version, user_id=who.user_id, centre_id=who.centre_id,
            created_at=now, expires_at=min(
                now + dt.timedelta(seconds=self.settings.grant_ttl_seconds), policy.expiry_time))
        self.session.add(grant)
        self._audit(who, "authorise_access", "success", encryption_id, f"grant={grant.grant_id}")
        return grant

    @audited("download", auth.ACCESS)
    def download(self, who, grant_id: str) -> tuple[str, bytes]:
        grant = self.session.get(AccessRequest, grant_id)
        if grant is None or (grant.user_id, grant.centre_id) != (who.user_id, who.centre_id):
            raise NotFound("Access grant not found")
        record = self._record(who, grant.encryption_id, lock=True)
        policy = self._check_access(who, record)  # conditions may have changed since the grant
        if grant.policy_version != policy.policy_version or self.clock() >= grant.expires_at:
            raise Forbidden("Access grant has expired")
        used = self.session.execute(update(AccessRequest).where(
            AccessRequest.grant_id == grant_id, AccessRequest.used_at.is_(None)
        ).values(used_at=self.clock()))
        if used.rowcount != 1:
            raise Forbidden("Access grant has already been used")
        data = self._open(who, record, "download")
        self._audit(who, "download", "success", record.encryption_id, f"grant={grant_id}")
        return record.paper_id, data

    # -- revocation and rotation -----------------------------------------------
    @audited("revoke", auth.REVOKE)
    def revoke(self, who, encryption_id: str, request: Revocation) -> ReleaseStatus:
        record = self._record(who, encryption_id, lock=True)
        if request.scope == "key":
            self._key(record).status = "revoked"
        else:
            self.session.add(AccessRevocation(
                encryption_id=encryption_id, scope=request.scope, target=request.target,
                reason=request.reason, revoked_by=who.user_id, revoked_at=self.clock()))
            policy = self._policy(record)
            if request.scope == "paper":
                if policy is None:
                    raise Conflict("Configure the release before revoking the whole paper")
                policy.state, policy.updated_at = "revoked", self.clock()
        self._audit(who, "revoke", "success", encryption_id,
                    f"{request.scope}:{request.target or ''} {request.reason}")
        self.session.flush()
        return self._status(record)

    @audited("rotate_key", auth.ROTATE)
    def rotate(self, who, encryption_id: str, mode: str = "rewrap") -> EncryptionMetadata:
        """rewrap: same data key under the active master key.
        reencrypt: new data key, new nonce and new ciphertext file."""
        record = self._record(who, encryption_id, lock=True)
        current = self._key(record)
        if current.status != "active":
            raise KeyUnavailable("A revoked key cannot be rotated")
        version, old_master, old_name = record.key_version, current.master_version, record.storage_name
        new_name = None
        if mode == "rewrap":
            current.wrapped_key, current.master_version = self.keys.rewrap(
                current.wrapped_key, old_master, self._key_context(record, version))
            new_version, new_master = version, current.master_version
        else:
            plaintext = self._open(who, record, "reencrypt")
            new_version = version + 1
            key, wrapped, new_master = self.keys.generate_data_key(
                self._key_context(record, new_version))
            blob, record.nonce = crypto.encrypt(
                plaintext, key, self._file_context(record, new_version))
            new_name = f"{record.encryption_id}-v{new_version}.spe"
            current.status = "retired"
            self.session.add(KeyMetadata(
                key_id=record.key_id, key_version=new_version, encryption_id=encryption_id,
                provider=self.keys.name, master_version=new_master, wrapped_key=wrapped,
                status="active", created_at=self.clock()))
            record.key_version, record.storage_name = new_version, new_name
            record.ciphertext_hash = crypto.sha256(blob)
        self.session.add(KeyRotation(
            encryption_id=encryption_id, key_id=record.key_id, mode=mode, from_version=version,
            to_version=new_version, from_master=old_master, to_master=new_master,
            rotated_by=who.user_id, rotated_at=self.clock()))
        self._audit(who, "rotate_key", "success", encryption_id, f"{mode} v{version}->v{new_version}")
        self.session.flush()
        if new_name:
            self._path(new_name).unlink(missing_ok=True)  # leftover of an interrupted attempt
            self._write(new_name, blob)
        self.session.commit()
        if new_name:
            self._path(old_name).unlink(missing_ok=True)
        return self._metadata(record)

    @audited("read_audit", auth.AUDIT)
    def history(self, who, encryption_id: str | None = None, limit: int = 100, offset: int = 0):
        events = select(AuditEvent).where(AuditEvent.institution_id == who.institution_id)
        rotations = (select(KeyRotation).join(
            EncryptionRecord, EncryptionRecord.encryption_id == KeyRotation.encryption_id)
            .where(EncryptionRecord.institution_id == who.institution_id))
        if encryption_id:
            events = events.where(AuditEvent.encryption_id == encryption_id)
            rotations = rotations.where(KeyRotation.encryption_id == encryption_id)
        return {
            "events": list(self.session.scalars(events.order_by(AuditEvent.id.desc())
                                                .limit(limit).offset(offset))),
            "rotations": list(self.session.scalars(rotations.order_by(KeyRotation.id.desc())
                                                   .limit(limit).offset(offset)))}
