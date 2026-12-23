"""create fingerprinting tables (fp_*)

Revision ID: fp_0001
"""
import sqlalchemy as sa
from alembic import op

revision, down_revision, branch_labels, depends_on = "fp_0001", None, None, None


def _id(name):
    return sa.Column(name, sa.String(36), primary_key=True)


def _s(name, n=64, **kw):
    return sa.Column(name, sa.String(n), nullable=False, **kw)


def _ts(name):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False)


def _fp(**kw):
    return sa.Column("fingerprint_id", sa.String(36),
                     sa.ForeignKey("fp_records.fingerprint_id", ondelete="RESTRICT"), nullable=False, **kw)


def upgrade() -> None:
    op.create_table(
        "fp_records", _id("fingerprint_id"), _s("paper_id"), _s("exam_id"), _s("centre_id"),
        _s("distribution_id"), _s("fingerprint_code", 16, unique=True), _s("tracking_code", 14, unique=True),
        _s("fingerprint_method"), sa.Column("fingerprint_version", sa.Integer, nullable=False),
        _ts("creation_timestamp"), _s("verification_status", 24),
        sa.UniqueConstraint("paper_id", "exam_id", "centre_id", "distribution_id", name="uq_fp_records_target"))
    op.create_table(
        "fp_assignments", _id("assignment_id"), _fp(unique=True), _s("generation_id"), _s("distribution_id"),
        _s("assigned_by"), _ts("assigned_at"), _s("status", 16))
    op.create_table(
        "fp_watermarks", _id("watermark_id"), _fp(unique=True), sa.Column("config", sa.JSON, nullable=False),
        sa.Column("page_count", sa.Integer, nullable=False), sa.Column("warnings", sa.JSON, nullable=False),
        _ts("created_at"))
    op.create_table(
        "fp_document_hashes", _id("hash_id"), _fp(unique=True), _s("original_sha256"), _s("output_sha256"),
        _ts("created_at"))
    op.create_table(
        "fp_verification_reports", _id("report_id"), _s("requested_by"), _s("uploaded_sha256"),
        _s("outcome", 32), sa.Column("report", sa.JSON, nullable=False), _ts("created_at"))
    op.create_table(
        "fp_detection_events", _id("event_id"),
        sa.Column("report_id", sa.String(36), sa.ForeignKey("fp_verification_reports.report_id"), nullable=False),
        _fp(), _s("method", 48), sa.Column("confidence", sa.Float, nullable=False), _ts("created_at"))
    op.create_table(
        "fp_audit_events", _id("event_id"), _s("event_type", 48), _s("actor_user_id"), _s("subject_id"),
        _ts("created_at"))
    for table, columns in INDEXES.items():
        for column in columns:
            op.create_index(f"ix_{table}_{column}", table, [column])


INDEXES = {
    "fp_records": ["paper_id", "exam_id", "centre_id"],
    "fp_assignments": ["distribution_id", "assigned_by"],
    "fp_document_hashes": ["original_sha256", "output_sha256"],
    "fp_verification_reports": ["requested_by", "uploaded_sha256"],
    "fp_detection_events": ["report_id", "fingerprint_id"],
    "fp_audit_events": ["event_type", "actor_user_id", "subject_id"],
}


def downgrade() -> None:
    for table in ("fp_audit_events", "fp_detection_events", "fp_verification_reports",
                  "fp_document_hashes", "fp_watermarks", "fp_assignments", "fp_records"):
        op.drop_table(table)
