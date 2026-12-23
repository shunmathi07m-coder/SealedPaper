BEGIN;
CREATE TABLE forensic_investigations (
  investigation_id VARCHAR(36) PRIMARY KEY,
  investigator_id VARCHAR(64) NOT NULL,
  analysis_status VARCHAR(16) NOT NULL
    CHECK (analysis_status IN ('UPLOADED','ANALYZING','COMPLETED','FAILED')),
  outcome VARCHAR(64), confidence_score DOUBLE PRECISION,
  paper_id VARCHAR(64), exam_id VARCHAR(64), centre_id VARCHAR(64),
  fingerprint_id VARCHAR(128), generation_id VARCHAR(64),
  created_at VARCHAR(40) NOT NULL);
CREATE INDEX ix_forensic_inv_created ON forensic_investigations (created_at);
CREATE TABLE forensic_evidence (
  evidence_id VARCHAR(36) PRIMARY KEY,
  investigation_id VARCHAR(36) NOT NULL UNIQUE REFERENCES forensic_investigations,
  original_filename VARCHAR(200) NOT NULL, uploaded_file_hash VARCHAR(64) NOT NULL,
  size_bytes INTEGER NOT NULL, media_type VARCHAR(64) NOT NULL, extension VARCHAR(8) NOT NULL);
CREATE INDEX ix_forensic_evidence_hash ON forensic_evidence (uploaded_file_hash);
CREATE TABLE forensic_analysis_results (
  analysis_id VARCHAR(36) PRIMARY KEY,
  investigation_id VARCHAR(36) NOT NULL REFERENCES forensic_investigations,
  completed_at VARCHAR(40) NOT NULL, payload JSONB NOT NULL);
CREATE INDEX ix_forensic_analysis_inv ON forensic_analysis_results (investigation_id);
CREATE TABLE forensic_fingerprint_matches (
  id SERIAL PRIMARY KEY,
  analysis_id VARCHAR(36) NOT NULL REFERENCES forensic_analysis_results,
  fingerprint_id VARCHAR(128) NOT NULL, paper_id VARCHAR(64) NOT NULL,
  centre_id VARCHAR(64) NOT NULL, method VARCHAR(128) NOT NULL,
  quality DOUBLE PRECISION NOT NULL, authenticated BOOLEAN);
CREATE INDEX ix_forensic_match_fp ON forensic_fingerprint_matches (fingerprint_id);
CREATE TABLE forensic_blockchain_results (
  id SERIAL PRIMARY KEY,
  analysis_id VARCHAR(36) NOT NULL REFERENCES forensic_analysis_results,
  record_type VARCHAR(32) NOT NULL, reference_id VARCHAR(128),
  status VARCHAR(16) NOT NULL, tx_hash VARCHAR(80));
CREATE TABLE forensic_reports (
  report_id VARCHAR(36) PRIMARY KEY,
  investigation_id VARCHAR(36) NOT NULL REFERENCES forensic_investigations,
  analysis_id VARCHAR(36) NOT NULL, generated_by VARCHAR(64) NOT NULL,
  sha256 VARCHAR(64) NOT NULL, created_at VARCHAR(40) NOT NULL);
CREATE TABLE forensic_activity (
  id SERIAL PRIMARY KEY,
  investigation_id VARCHAR(36) NOT NULL REFERENCES forensic_investigations,
  seq INTEGER NOT NULL, action VARCHAR(40) NOT NULL, actor_id VARCHAR(64) NOT NULL,
  details JSONB NOT NULL, timestamp VARCHAR(40) NOT NULL,
  prev_hash VARCHAR(64) NOT NULL, entry_hash VARCHAR(64) NOT NULL,
  UNIQUE (investigation_id, seq));

CREATE FUNCTION forensic_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN RAISE EXCEPTION '% is append-only', TG_TABLE_NAME; END $$;
DO $$ DECLARE t text; BEGIN
  FOREACH t IN ARRAY ARRAY['forensic_activity','forensic_evidence','forensic_analysis_results',
      'forensic_fingerprint_matches','forensic_blockchain_results','forensic_reports'] LOOP
    EXECUTE format('CREATE TRIGGER %I_ro BEFORE UPDATE OR DELETE ON %I
      FOR EACH ROW EXECUTE FUNCTION forensic_append_only()', t, t);
    EXECUTE format('CREATE TRIGGER %I_nt BEFORE TRUNCATE ON %I
      FOR EACH STATEMENT EXECUTE FUNCTION forensic_append_only()', t, t);
  END LOOP;
END $$;
COMMIT;
