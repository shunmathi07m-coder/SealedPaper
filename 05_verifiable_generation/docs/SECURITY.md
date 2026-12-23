# Security, randomness limitations and failure handling

## What commit-reveal does and does not give
The server commits before any contribution, and the contributor commits without seeing the server secret.
So neither can choose a value after seeing the other's, **if they do not collude**. It does **not** guarantee
unbiased randomness:

- The server receives the reveal and could abort if it dislikes the resulting paper.
- A contributor can refuse to reveal.
- The server operator knows every input and can predict the paper before release.
- Server and contributor together control the seed.
- The local CSPRNG source is not a public VRF, and nothing proves how the secret was produced.

An external VRF adds an input neither chose, but withholding or delaying it is still possible.

## Timeout and failure strategy
| Stage | Deadline | Result |
|---|---|---|
| Awaiting contributor commitment | commit timeout | session FAILED |
| Awaiting reveal | reveal timeout | session FAILED |
| Ready, seed not derived | one further reveal timeout after the reveal deadline | session FAILED |

- Failed sessions are final. A secret is never reused and there is no fallback to server-only randomness.
- A retry is a new session with new secrets.
- Only one open session per paper. After 3 failures (configurable) for a `paper_id`, further sessions are
  refused until someone investigates. There is deliberately no API to reset this.
- Each manifest lists all earlier sessions of the exam; each verification report lists all sessions of the paper,
  including later ones. Changing `paper_id` evades the limit but not the disclosure.
- A wrong reveal is rejected without failing the session, so it can be corrected before the deadline.

**Auditors should review** failed sessions, and derived sessions whose paper was not used.

## Protections
- Secrets come from `secrets`; secrets and committed content are AES-256-GCM encrypted at rest. Seeds are never
  stored or exposed over HTTP.
- Server, contributor and seed fingerprints are unique, which rejects reuse.
- PostgreSQL triggers block changes to evidence; manifests are signed.

## Remaining risks and operator duties
- A database owner or superuser can drop triggers. A holder of the signing key can re-sign a manifest, and a
  dishonest operator can rebuild all records. **Publish or lodge `server_commitment` when created and
  `manifest_hash` at generation with an external party** (notary, transparency log), then pass the hash as
  `expected_manifest_hash` / `--anchor`. The module does not do this publishing.
- Auditors must obtain the trust file (public keys) independently of the server and bundle.
- The offline verifier proves the bundle is self-consistent against those keys. It cannot see other sessions
  or compare with the live database.
- Audit bundles contain plaintext questions and revealed secrets: protect them.
- Keep keys in a KMS or secrets manager. Key rotation is not implemented; changing the master key makes
  existing records unreadable, and changing the signing key requires keeping the old public key.
- Use TLS, never log request bodies for `/reveal`, and rate-limit the public endpoint.
- Verification covers question IDs and order, not the rendered or printed paper.
- This module has not had an independent security review.
