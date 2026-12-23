"""Submission, status tracking and verification."""
import threading
from contextlib import contextmanager

from sqlalchemy import select, text

from . import audit, models as m
from .commitments import bytes32, manifest_hash

FP_STATUS = {"assigned": 1, "revoked": 2}
DIST_STATUS = {"dispatched": 1, "delivered": 2, "failed": 3, "revoked": 4}
EVENT_KINDS = {
    "paper_generated": 1, "fingerprint_assigned": 2, "paper_released": 3,
    "paper_distributed": 4, "access_authorised": 5, "leak_investigated": 6,
    "verification_completed": 7,
}
TABLES = {"paper": m.PaperCommitment, "fingerprint": m.FingerprintCommitment,
          "distribution": m.DistributionCommitment, "security_event": m.SecurityEventReference}


class NotFound(Exception):
    pass


class Conflict(Exception):
    pass


class AuditService:
    def __init__(self, session_factory, chain, salter):
        self.sessions, self.chain, self.salter = session_factory, chain, salter
        self._lock = threading.Lock()

    @contextmanager
    def _signer_lock(self):
        """Serialise nonce allocation across threads and, on PostgreSQL, processes."""
        with self._lock, self.sessions() as s:
            if s.get_bind().dialect.name == "postgresql":
                s.execute(text("SELECT pg_advisory_xact_lock(739201)"))
            yield

    # ---------- submission ----------
    def _set_status(self, s, tx, status):
        if tx.status != status:
            tx.status = status
            s.add(m.TransactionStatusRecord(transaction_id=tx.id, status=status))

    def _submit(self, user_id, paper_id, key, function, args, apply, rollback=None):
        """apply(session, tx_id) writes the domain row in the same commit as the signed tx."""
        digest = manifest_hash({"args": args})
        with self._signer_lock():
            with self.sessions() as s:
                prior = s.scalars(select(m.BlockchainTransaction)
                                  .where(m.BlockchainTransaction.idempotency_key == key)
                                  .order_by(m.BlockchainTransaction.attempt.desc())).first()
                if prior and prior.status != "FAILED":
                    if prior.args_digest != digest:
                        raise Conflict("this record was already submitted with different values")
                    return self.refresh(prior.tx_hash)
                signed = self.chain.sign(function, args)
                tx = m.BlockchainTransaction(
                    idempotency_key=key, attempt=prior.attempt + 1 if prior else 1,
                    args_digest=digest, operation=function, chain_id=self.chain.chain_id,
                    contract_address=self.chain.address, status="SIGNED", rollback=rollback,
                    paper_id=paper_id, user_id=user_id, **signed)
                s.add(tx)
                s.flush()
                s.add(m.TransactionStatusRecord(transaction_id=tx.id, status="SIGNED"))
                apply(s, tx.id)
                s.commit()  # durable before broadcast
                try:
                    self.chain.broadcast(tx.raw_tx)
                    self._set_status(s, tx, "PENDING")
                except Exception as exc:  # it may or may not have reached the node
                    tx.error = f"broadcast: {type(exc).__name__}"
                    self._set_status(s, tx, "UNKNOWN")
                s.commit()
                tx_hash = tx.tx_hash
        return self.refresh(tx_hash)

    def refresh(self, tx_hash: str) -> dict:
        """CONFIRMED only with a successful receipt that has enough confirmations."""
        with self.sessions() as s:
            tx = s.scalars(select(m.BlockchainTransaction)
                           .where(m.BlockchainTransaction.tx_hash == tx_hash.lower())).first()
            if not tx:
                raise NotFound("unknown transaction")
            r = self.chain.receipt(tx.tx_hash)
            if r is None and tx.status != "FAILED":
                if self.chain.nonce_used(tx.sender, tx.nonce):
                    r = self.chain.receipt(tx.tx_hash)
                    if r is None:
                        tx.error = "nonce consumed by another transaction"
                        self._fail(s, tx)
                else:
                    try:
                        self.chain.broadcast(tx.raw_tx)  # same signed bytes: safe to resend
                    except Exception:
                        pass  # already known, or node unavailable
                    self._set_status(s, tx, "PENDING")
            if r is not None:
                tx.block_number, tx.block_hash = r["block_number"], r["block_hash"]
                tx.block_timestamp, tx.gas_used = r["block_timestamp"], r["gas_used"]
                if r["confirmations"] < self.chain.confirmations:
                    self._set_status(s, tx, "PENDING")
                elif r["status"] == 1:
                    tx.error = None
                    self._set_status(s, tx, "CONFIRMED")
                else:
                    tx.error = "reverted on chain"
                    self._fail(s, tx)
            s.commit()
            return self._tx_dict(tx, r)

    def _fail(self, s, tx):
        if tx.status != "FAILED" and tx.rollback:
            row = s.scalars(select(TABLES[tx.rollback["kind"]]).filter_by(ref=tx.rollback["ref"])).one()
            row.status = tx.rollback["status"]
        self._set_status(s, tx, "FAILED")

    @staticmethod
    def _tx_dict(tx, receipt=None):
        keys = ("tx_hash", "operation", "status", "chain_id", "contract_address", "block_number",
                "block_hash", "block_timestamp", "gas_used", "error", "attempt")
        out = {k: getattr(tx, k) for k in keys}
        out["confirmations"] = receipt["confirmations"] if receipt else 0
        return out

    # ---------- operations ----------
    @staticmethod
    def _upsert(s, table, ref, **values):
        row = s.scalars(select(table).filter_by(ref=ref)).first()
        if not row:
            row = table(ref=ref)
            s.add(row)
        for k, v in values.items():
            setattr(row, k, v)

    def _committed_paper(self, paper_id):
        with self.sessions() as s:
            row = s.scalars(select(m.PaperCommitment).filter_by(paper_id=paper_id)).first()
        if not row:
            raise NotFound("paper has no commitment")
        return row

    def register_paper(self, user_id, paper_id, exam_id, generation_id, question_bank_hash,
                       blueprint_hash, manifest_hash, generated_at):
        ref = self.salter.ref("paper", paper_id)
        v = dict(exam_ref=self.salter.ref("exam", exam_id),
                 generation_ref=self.salter.ref("generation", generation_id),
                 question_bank_hash=bytes32(question_bank_hash),
                 blueprint_hash=bytes32(blueprint_hash), manifest_hash=bytes32(manifest_hash),
                 generated_at=generated_at)
        args = [(ref, *v.values())]
        return self._submit(user_id, paper_id, f"paper:{ref}", "commitPaper", args,
                            lambda s, tx: self._upsert(
                                s, m.PaperCommitment, ref, paper_id=paper_id, paper_ref=ref,
                                exam_id=exam_id, generation_id=generation_id, tx_id=tx, **v))

    def register_fingerprint(self, user_id, paper_id, fingerprint_id, centre_id,
                             fingerprint_hash, assigned_at):
        paper = self._committed_paper(paper_id)
        ref = self.salter.ref("fingerprint", fingerprint_id)
        fp = self.salter.ref("fingerprint-value", bytes32(fingerprint_hash))
        centre = self.salter.ref("centre", centre_id)
        return self._submit(
            user_id, paper_id, f"fingerprint:{ref}", "assignFingerprint",
            [ref, paper.ref, fp, centre, assigned_at],
            lambda s, tx: self._upsert(
                s, m.FingerprintCommitment, ref, paper_id=paper_id, paper_ref=paper.ref,
                fingerprint_id=fingerprint_id, centre_id=centre_id, fingerprint_hash=fp,
                centre_ref=centre, assigned_at=assigned_at, status=1, tx_id=tx))

    def register_distribution(self, user_id, paper_id, distribution_id, centre_id, event_hash,
                              distributed_at, status):
        paper = self._committed_paper(paper_id)
        ref = self.salter.ref("distribution", distribution_id)
        centre, digest = self.salter.ref("centre", centre_id), bytes32(event_hash)
        code = DIST_STATUS[status]
        return self._submit(
            user_id, paper_id, f"distribution:{ref}", "recordDistribution",
            [ref, paper.ref, centre, digest, distributed_at, code],
            lambda s, tx: self._upsert(
                s, m.DistributionCommitment, ref, paper_id=paper_id, paper_ref=paper.ref,
                distribution_id=distribution_id, centre_id=centre_id, centre_ref=centre,
                event_hash=digest, distributed_at=distributed_at, status=code, tx_id=tx))

    def change_status(self, user_id, kind, external_id, status):
        """Revoke a fingerprint or move a distribution to a new status."""
        domain = "fingerprint" if kind == "fingerprint" else "distribution"
        ref = self.salter.ref(domain, external_id)
        with self.sessions() as s:
            row = s.scalars(select(TABLES[kind]).filter_by(ref=ref)).first()
        if not row:
            raise NotFound(f"unknown {kind}")
        if kind == "fingerprint":
            code, function, args = FP_STATUS["revoked"], "revokeFingerprint", [ref]
        else:
            code = DIST_STATUS[status]
            function, args = "updateDistributionStatus", [ref, code]

        def apply(s, tx):
            self._upsert(s, TABLES[kind], ref, status=code, status_tx_id=tx)

        return self._submit(user_id, row.paper_id, f"{kind}-status:{ref}:{code}", function, args,
                            apply, {"kind": kind, "ref": ref, "status": row.status})

    def record_event(self, user_id, paper_id, event_id, kind, data_hash, occurred_at):
        paper = self._committed_paper(paper_id)
        ref = self.salter.ref("event", event_id)
        digest, code = bytes32(data_hash), EVENT_KINDS[kind]
        return self._submit(
            user_id, paper_id, f"event:{ref}", "recordSecurityEvent",
            [ref, paper.ref, code, digest, occurred_at],
            lambda s, tx: self._upsert(
                s, m.SecurityEventReference, ref, paper_id=paper_id, paper_ref=paper.ref,
                event_id=event_id, kind=code, data_hash=digest, occurred_at=occurred_at, tx_id=tx))

    # ---------- retrieval and verification ----------
    def get_record(self, paper_id):
        ref = self.salter.ref("paper", paper_id)
        record = self.chain.get_record("paper", ref, self.chain.confirmed_block())
        if record is None:
            raise NotFound("no confirmed on-chain commitment")
        return {"paper_ref": ref, "source": "blockchain", "record": record}

    def _finding(self, kind, ref, row, block):
        txs = []
        if row:
            with self.sessions() as s:
                ids = [i for i in (row.tx_id, getattr(row, "status_tx_id", None)) if i]
                hashes = [s.get(m.BlockchainTransaction, i).tx_hash for i in ids]
            txs = [self.refresh(h) for h in hashes]
            with self.sessions() as s:  # reload: refresh may have rolled back a status
                row = s.get(TABLES[kind], row.id)
        expected = {f: getattr(row, f) for f in audit.FIELDS[kind]} if row else None
        finding = audit.compare(kind, ref, expected, self.chain.get_record(kind, ref, block),
                                self.chain.get_record(kind, ref),
                                txs[-1]["status"] if txs else None)
        finding["transactions"] = txs
        for t in txs:
            receipt = self.chain.receipt(t["tx_hash"])
            wrong = receipt and str(receipt["to"]).lower() != self.chain.address.lower()
            if wrong or (t["status"] == "FAILED" and finding["result"] == "VERIFIED"):
                finding["result"] = "MISMATCH"
                finding["mismatched_fields"].append("transaction_receipt")
        return finding

    def verify_one(self, kind, external_id):
        ref = self.salter.ref(kind, external_id)
        with self.sessions() as s:
            row = s.scalars(select(TABLES[kind]).filter_by(ref=ref)).first()
        return self._finding(kind, ref, row, self.chain.confirmed_block())

    def audit_paper(self, paper_id, supplied_manifest_hash=None):
        """Full report. A caller-supplied manifest hash is checked against the chain directly."""
        ref = self.salter.ref("paper", paper_id)
        block = self.chain.confirmed_block()
        with self.sessions() as s:
            paper = s.scalars(select(m.PaperCommitment).filter_by(ref=ref)).first()
            rows = [(k, r) for k in ("fingerprint", "distribution", "security_event")
                    for r in s.scalars(select(TABLES[k]).filter_by(paper_ref=ref).order_by(TABLES[k].id))]
        findings = [self._finding("paper", ref, paper, block)]
        findings += [self._finding(k, r.ref, r, block) for k, r in rows]

        # Records that exist on chain but were never in (or were deleted from) the database.
        logs = self.chain.events({"paperRef": ref}, to_block=block)
        known = {f["reference"] for f in findings}
        created = {"FingerprintAssigned": ("fingerprint", "fingerprintRef"),
                   "DistributionRecorded": ("distribution", "distributionRef"),
                   "SecurityEventRecorded": ("security_event", "eventRef")}
        for log in logs:
            if log["event"] in created:
                kind, arg = created[log["event"]]
                if log["args"][arg] not in known:
                    findings.append(self._finding(kind, log["args"][arg], None, block))

        if supplied_manifest_hash:
            on_chain = findings[0]["on_chain"]
            supplied = bytes32(supplied_manifest_hash)
            actual = on_chain["manifest_hash"] if on_chain else None
            findings.append({
                "record_type": "supplied_manifest", "reference": ref,
                "result": "VERIFIED" if actual == supplied else
                          "MISMATCH" if actual else "MISSING_ON_CHAIN",
                "supplied": supplied, "on_chain": actual})
        return audit.build_report(
            ref, findings, paper_id=paper_id, network=self.chain.network,
            chain_id=self.chain.chain_id, contract_address=self.chain.address,
            verified_at_block=block, events=logs)

    def exam_history(self, exam_id):
        exam_ref = self.salter.ref("exam", exam_id)
        with self.sessions() as s:
            known = {p.ref: p.paper_id for p in
                     s.scalars(select(m.PaperCommitment).filter_by(exam_id=exam_id))}
        on_chain = [e["args"]["paperRef"] for e in
                    self.chain.events({"examRef": exam_ref}, names=("PaperCommitted",))]
        papers = []
        for ref in dict.fromkeys([*known, *on_chain]):
            with self.sessions() as s:
                txs = []
                if ref in known:
                    txs = [self._tx_dict(t) for t in s.scalars(
                        select(m.BlockchainTransaction).filter_by(paper_id=known[ref])
                        .order_by(m.BlockchainTransaction.id))]
            papers.append({"paper_id": known.get(ref), "paper_ref": ref,
                           "missing_from_database": ref not in known,
                           "events": self.chain.events({"paperRef": ref}),
                           "database_transactions": txs})
        return {"exam_id": exam_id, "exam_ref": exam_ref, "papers": papers}
