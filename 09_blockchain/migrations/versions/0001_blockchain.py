"""blockchain audit tables

Revision ID: 0001
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "bc_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("idempotency_key", sa.String(160), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False),
        sa.Column("args_digest", sa.String(66), nullable=False),
        sa.Column("operation", sa.String(40), nullable=False),
        sa.Column("chain_id", sa.BigInteger(), nullable=False),
        sa.Column("contract_address", sa.String(42), nullable=False),
        sa.Column("tx_hash", sa.String(66), nullable=False, unique=True),
        sa.Column("raw_tx", sa.Text(), nullable=False),
        sa.Column("sender", sa.String(42), nullable=False),
        sa.Column("nonce", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("block_number", sa.BigInteger(), nullable=True),
        sa.Column("block_hash", sa.String(66), nullable=True),
        sa.Column("block_timestamp", sa.BigInteger(), nullable=True),
        sa.Column("gas_used", sa.BigInteger(), nullable=True),
        sa.Column("error", sa.String(200), nullable=True),
        sa.Column("rollback", sa.JSON(), nullable=True),
        sa.Column("paper_id", sa.String(64), nullable=False),
        sa.Column("user_id", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("idempotency_key", "attempt"),
    )
    op.create_table(
        "bc_transaction_status",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("transaction_id", sa.Integer(), sa.ForeignKey("bc_transactions.id"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("recorded_at", sa.DateTime(), nullable=False),
    )
    op.create_table(
        "bc_paper_commitments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ref", sa.String(66), nullable=False, unique=True),
        sa.Column("paper_id", sa.String(64), nullable=False),
        sa.Column("paper_ref", sa.String(66), nullable=False),
        sa.Column("tx_id", sa.Integer(), sa.ForeignKey("bc_transactions.id"), nullable=False),
        sa.Column("exam_id", sa.String(64), nullable=False),
        sa.Column("generation_id", sa.String(64), nullable=False),
        sa.Column("exam_ref", sa.String(66), nullable=False),
        sa.Column("generation_ref", sa.String(66), nullable=False),
        sa.Column("question_bank_hash", sa.String(66), nullable=False),
        sa.Column("blueprint_hash", sa.String(66), nullable=False),
        sa.Column("manifest_hash", sa.String(66), nullable=False),
        sa.Column("generated_at", sa.BigInteger(), nullable=False),
    )
    op.create_table(
        "bc_fingerprint_commitments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ref", sa.String(66), nullable=False, unique=True),
        sa.Column("paper_id", sa.String(64), nullable=False),
        sa.Column("paper_ref", sa.String(66), nullable=False),
        sa.Column("tx_id", sa.Integer(), sa.ForeignKey("bc_transactions.id"), nullable=False),
        sa.Column("fingerprint_id", sa.String(64), nullable=False),
        sa.Column("centre_id", sa.String(64), nullable=False),
        sa.Column("fingerprint_hash", sa.String(66), nullable=False),
        sa.Column("centre_ref", sa.String(66), nullable=False),
        sa.Column("assigned_at", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("status_tx_id", sa.Integer(), sa.ForeignKey("bc_transactions.id"), nullable=True),
    )
    op.create_table(
        "bc_distribution_commitments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ref", sa.String(66), nullable=False, unique=True),
        sa.Column("paper_id", sa.String(64), nullable=False),
        sa.Column("paper_ref", sa.String(66), nullable=False),
        sa.Column("tx_id", sa.Integer(), sa.ForeignKey("bc_transactions.id"), nullable=False),
        sa.Column("distribution_id", sa.String(64), nullable=False),
        sa.Column("centre_id", sa.String(64), nullable=False),
        sa.Column("centre_ref", sa.String(66), nullable=False),
        sa.Column("event_hash", sa.String(66), nullable=False),
        sa.Column("distributed_at", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Integer(), nullable=False),
        sa.Column("status_tx_id", sa.Integer(), sa.ForeignKey("bc_transactions.id"), nullable=True),
    )
    op.create_table(
        "bc_security_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("ref", sa.String(66), nullable=False, unique=True),
        sa.Column("paper_id", sa.String(64), nullable=False),
        sa.Column("paper_ref", sa.String(66), nullable=False),
        sa.Column("tx_id", sa.Integer(), sa.ForeignKey("bc_transactions.id"), nullable=False),
        sa.Column("event_id", sa.String(64), nullable=False),
        sa.Column("kind", sa.Integer(), nullable=False),
        sa.Column("data_hash", sa.String(66), nullable=False),
        sa.Column("occurred_at", sa.BigInteger(), nullable=False),
    )
    op.create_index("ix_bc_transactions_idempotency_key", "bc_transactions", ["idempotency_key"])
    op.create_index("ix_bc_transactions_status", "bc_transactions", ["status"])
    op.create_index("ix_bc_transactions_paper_id", "bc_transactions", ["paper_id"])
    op.create_index("ix_bc_transaction_status_transaction_id", "bc_transaction_status", ["transaction_id"])
    op.create_index("ix_bc_paper_commitments_paper_id", "bc_paper_commitments", ["paper_id"])
    op.create_index("ix_bc_paper_commitments_exam_id", "bc_paper_commitments", ["exam_id"])
    op.create_index("ix_bc_fingerprint_commitments_paper_id", "bc_fingerprint_commitments", ["paper_id"])
    op.create_index("ix_bc_fingerprint_commitments_fingerprint_id", "bc_fingerprint_commitments", ["fingerprint_id"])
    op.create_index("ix_bc_distribution_commitments_paper_id", "bc_distribution_commitments", ["paper_id"])
    op.create_index("ix_bc_distribution_commitments_distribution_id", "bc_distribution_commitments", ["distribution_id"])
    op.create_index("ix_bc_security_events_paper_id", "bc_security_events", ["paper_id"])
    op.create_index("ix_bc_security_events_event_id", "bc_security_events", ["event_id"])


def downgrade():
    for table in ("bc_security_events", "bc_distribution_commitments", "bc_fingerprint_commitments",
                  "bc_paper_commitments", "bc_transaction_status", "bc_transactions"):
        op.drop_table(table)
