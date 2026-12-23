-- Destroys forensic records. Export them first.
BEGIN;
DROP TABLE forensic_activity, forensic_reports, forensic_blockchain_results,
  forensic_fingerprint_matches, forensic_analysis_results, forensic_evidence,
  forensic_investigations;
DROP FUNCTION forensic_append_only();
COMMIT;
