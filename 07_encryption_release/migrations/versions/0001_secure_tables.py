"""Encryption and release tables, with an append-only audit log"""
from alembic import op

revision = "0001_secure_tables"
down_revision = None

STATEMENTS = [
    """CREATE TABLE enc_audit_events (
	id SERIAL NOT NULL, 
	timestamp TIMESTAMP WITH TIME ZONE NOT NULL, 
	institution_id VARCHAR(100) NOT NULL, 
	user_id VARCHAR(100) NOT NULL, 
	role_id VARCHAR(100) NOT NULL, 
	centre_id VARCHAR(100), 
	encryption_id VARCHAR(36), 
	action VARCHAR(40) NOT NULL, 
	outcome VARCHAR(10) NOT NULL, 
	detail TEXT, 
	PRIMARY KEY (id)
)""",
    """CREATE INDEX ix_enc_audit_events_encryption_id ON enc_audit_events (encryption_id)""",
    """CREATE INDEX ix_enc_audit_events_institution_id ON enc_audit_events (institution_id)""",
    """CREATE TABLE enc_records (
	encryption_id VARCHAR(36) NOT NULL, 
	institution_id VARCHAR(100) NOT NULL, 
	document_id VARCHAR(100) NOT NULL, 
	paper_id VARCHAR(100) NOT NULL, 
	exam_id VARCHAR(100) NOT NULL, 
	generation_id VARCHAR(100) NOT NULL, 
	key_id VARCHAR(36) NOT NULL, 
	key_version INTEGER NOT NULL, 
	nonce BYTEA NOT NULL, 
	plaintext_hash VARCHAR(64) NOT NULL, 
	ciphertext_hash VARCHAR(64) NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	storage_name VARCHAR(100) NOT NULL, 
	created_by VARCHAR(100) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (encryption_id), 
	CONSTRAINT uq_enc_document UNIQUE (institution_id, document_id), 
	UNIQUE (key_id), 
	UNIQUE (nonce)
)""",
    """CREATE INDEX ix_enc_records_paper_id ON enc_records (paper_id)""",
    """CREATE TABLE enc_access_requests (
	grant_id VARCHAR(36) NOT NULL, 
	encryption_id VARCHAR(36) NOT NULL, 
	policy_version INTEGER NOT NULL, 
	user_id VARCHAR(100) NOT NULL, 
	centre_id VARCHAR(100) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	used_at TIMESTAMP WITH TIME ZONE, 
	PRIMARY KEY (grant_id), 
	FOREIGN KEY(encryption_id) REFERENCES enc_records (encryption_id)
)""",
    """CREATE INDEX ix_enc_access_requests_encryption_id ON enc_access_requests (encryption_id)""",
    """CREATE TABLE enc_access_revocations (
	id SERIAL NOT NULL, 
	encryption_id VARCHAR(36) NOT NULL, 
	scope VARCHAR(10) NOT NULL, 
	target VARCHAR(100), 
	reason VARCHAR(500) NOT NULL, 
	revoked_by VARCHAR(100) NOT NULL, 
	revoked_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(encryption_id) REFERENCES enc_records (encryption_id)
)""",
    """CREATE INDEX ix_enc_access_revocations_encryption_id ON enc_access_revocations (encryption_id)""",
    """CREATE TABLE enc_key_rotations (
	id SERIAL NOT NULL, 
	encryption_id VARCHAR(36) NOT NULL, 
	key_id VARCHAR(36) NOT NULL, 
	mode VARCHAR(10) NOT NULL, 
	from_version INTEGER NOT NULL, 
	to_version INTEGER NOT NULL, 
	from_master VARCHAR(40) NOT NULL, 
	to_master VARCHAR(40) NOT NULL, 
	rotated_by VARCHAR(100) NOT NULL, 
	rotated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(encryption_id) REFERENCES enc_records (encryption_id)
)""",
    """CREATE INDEX ix_enc_key_rotations_encryption_id ON enc_key_rotations (encryption_id)""",
    """CREATE TABLE enc_keys (
	key_id VARCHAR(36) NOT NULL, 
	key_version INTEGER NOT NULL, 
	encryption_id VARCHAR(36) NOT NULL, 
	provider VARCHAR(40) NOT NULL, 
	master_version VARCHAR(40) NOT NULL, 
	wrapped_key BYTEA NOT NULL, 
	status VARCHAR(10) NOT NULL, 
	created_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (key_id, key_version), 
	CONSTRAINT ck_enc_key_status CHECK (status in ('active','retired','revoked')), 
	FOREIGN KEY(encryption_id) REFERENCES enc_records (encryption_id)
)""",
    """CREATE INDEX ix_enc_keys_encryption_id ON enc_keys (encryption_id)""",
    """CREATE TABLE enc_release_approvals (
	id SERIAL NOT NULL, 
	encryption_id VARCHAR(36) NOT NULL, 
	policy_version INTEGER NOT NULL, 
	user_id VARCHAR(100) NOT NULL, 
	role_id VARCHAR(100) NOT NULL, 
	approved BOOLEAN NOT NULL, 
	comment VARCHAR(500), 
	decided_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (id), 
	CONSTRAINT uq_enc_one_decision_per_user UNIQUE (encryption_id, policy_version, user_id), 
	FOREIGN KEY(encryption_id) REFERENCES enc_records (encryption_id)
)""",
    """CREATE INDEX ix_enc_release_approvals_encryption_id ON enc_release_approvals (encryption_id)""",
    """CREATE TABLE enc_release_policies (
	encryption_id VARCHAR(36) NOT NULL, 
	policy_version INTEGER NOT NULL, 
	mode VARCHAR(10) NOT NULL, 
	release_time TIMESTAMP WITH TIME ZONE, 
	expiry_time TIMESTAMP WITH TIME ZONE NOT NULL, 
	centre_ids JSON NOT NULL, 
	required_approvals INTEGER NOT NULL, 
	state VARCHAR(12) NOT NULL, 
	requested_by VARCHAR(100), 
	released_at TIMESTAMP WITH TIME ZONE, 
	updated_at TIMESTAMP WITH TIME ZONE NOT NULL, 
	PRIMARY KEY (encryption_id), 
	FOREIGN KEY(encryption_id) REFERENCES enc_records (encryption_id)
)""",
]

AUDIT_GUARD = [
    """CREATE FUNCTION enc_audit_append_only() RETURNS trigger LANGUAGE plpgsql AS
    $$ BEGIN RAISE EXCEPTION 'enc_audit_events is append-only'; END $$""",
    """CREATE TRIGGER enc_audit_no_change BEFORE UPDATE OR DELETE ON enc_audit_events
    FOR EACH ROW EXECUTE FUNCTION enc_audit_append_only()""",
    """CREATE TRIGGER enc_audit_no_truncate BEFORE TRUNCATE ON enc_audit_events
    FOR EACH STATEMENT EXECUTE FUNCTION enc_audit_append_only()""",
]


def upgrade():
    for statement in STATEMENTS + AUDIT_GUARD:
        op.execute(statement)


def downgrade():
    op.execute("DROP TABLE enc_release_policies")
    op.execute("DROP TABLE enc_release_approvals")
    op.execute("DROP TABLE enc_keys")
    op.execute("DROP TABLE enc_key_rotations")
    op.execute("DROP TABLE enc_access_revocations")
    op.execute("DROP TABLE enc_access_requests")
    op.execute("DROP TABLE enc_records")
    op.execute("DROP TABLE enc_audit_events")
    op.execute("DROP FUNCTION enc_audit_append_only()")
