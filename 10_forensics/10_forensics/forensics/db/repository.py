"""PostgreSQL repository with the same interface as InMemoryRepository."""
from __future__ import annotations

from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

from ..domain import chain_entry
from . import models as m

INV_FIELDS = ("investigation_id", "investigator_id", "analysis_status", "outcome",
              "confidence_score", "paper_id", "exam_id", "centre_id", "fingerprint_id",
              "generation_id", "created_at")
EV_FIELDS = ("evidence_id", "investigation_id", "original_filename", "uploaded_file_hash",
             "size_bytes", "media_type", "extension")
REPORT_FIELDS = ("report_id", "investigation_id", "analysis_id", "generated_by", "sha256",
                 "created_at")
ACT_FIELDS = ("investigation_id", "seq", "action", "actor_id", "details", "timestamp",
              "prev_hash", "entry_hash")


def pick(source, fields):
    return {f: getattr(source, f) for f in fields}


class SqlAlchemyRepository:
    def __init__(self, url: str):
        self.engine = create_engine(url, pool_pre_ping=True)
        self.Session = sessionmaker(self.engine, expire_on_commit=False)

    def add_investigation(self, inv):
        with self.Session.begin() as s:
            s.add(m.Investigation(**{f: inv[f] for f in INV_FIELDS}))
            s.flush()
            s.add(m.Evidence(**{f: inv[f] for f in EV_FIELDS}))

    def _joined(self):
        return select(m.Investigation, m.Evidence).join(
            m.Evidence, m.Evidence.investigation_id == m.Investigation.investigation_id)

    def get_investigation(self, investigation_id):
        with self.Session() as s:
            row = s.execute(self._joined().where(
                m.Investigation.investigation_id == investigation_id)).first()
            return {**pick(row[0], INV_FIELDS), **pick(row[1], EV_FIELDS)} if row else None

    def list_investigations(self, limit, offset):
        with self.Session() as s:
            q = self._joined().order_by(m.Investigation.created_at.desc())
            return [{**pick(i, INV_FIELDS), **pick(e, EV_FIELDS)}
                    for i, e in s.execute(q.limit(limit).offset(offset))]

    def claim_for_analysis(self, investigation_id):
        with self.Session.begin() as s:
            res = s.execute(update(m.Investigation).where(
                m.Investigation.investigation_id == investigation_id,
                m.Investigation.analysis_status != "ANALYZING",
            ).values(analysis_status="ANALYZING"))
            return res.rowcount == 1

    def update_investigation(self, investigation_id, **fields):
        with self.Session.begin() as s:
            s.execute(update(m.Investigation).where(
                m.Investigation.investigation_id == investigation_id).values(**fields))

    def add_analysis(self, a):
        with self.Session.begin() as s:
            s.add(m.AnalysisResult(analysis_id=a["analysis_id"],
                                   investigation_id=a["investigation_id"],
                                   completed_at=a["completed_at"], payload=a))
            s.flush()
            for x in a["matches"]:
                s.add(m.FingerprintMatch(analysis_id=a["analysis_id"], **x))
            for b in a["blockchain"]:
                s.add(m.BlockchainResult(analysis_id=a["analysis_id"], **{
                    k: b[k] for k in ("record_type", "reference_id", "status", "tx_hash")}))

    def latest_analysis(self, investigation_id):
        with self.Session() as s:
            q = select(m.AnalysisResult.payload).where(
                m.AnalysisResult.investigation_id == investigation_id
            ).order_by(m.AnalysisResult.completed_at.desc()).limit(1)
            return s.scalar(q)

    def add_report(self, report):
        with self.Session.begin() as s:
            s.add(m.Report(**report))

    def get_report(self, report_id):
        with self.Session() as s:
            row = s.get(m.Report, report_id)
            return pick(row, REPORT_FIELDS) if row else None

    def add_activity(self, investigation_id, action, actor, details):
        with self.Session.begin() as s:
            # Lock the parent row so concurrent writers extend the chain in order.
            s.execute(select(m.Investigation.investigation_id).where(
                m.Investigation.investigation_id == investigation_id).with_for_update())
            last = s.scalar(select(m.Activity).where(
                m.Activity.investigation_id == investigation_id
            ).order_by(m.Activity.seq.desc()).limit(1))
            s.add(m.Activity(**chain_entry(
                last.entry_hash if last else "0" * 64, investigation_id,
                last.seq + 1 if last else 1, action, actor, details)))

    def list_activity(self, investigation_id):
        with self.Session() as s:
            q = select(m.Activity).where(
                m.Activity.investigation_id == investigation_id).order_by(m.Activity.seq)
            return [pick(r, ACT_FIELDS) for r in s.scalars(q)]
