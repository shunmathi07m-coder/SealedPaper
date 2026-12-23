import secrets
from datetime import datetime, timedelta, timezone

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from sealedpaper_vg import crypto
from sealedpaper_vg.config import Settings
from sealedpaper_vg.devdata import sample_bank, sample_blueprint
from sealedpaper_vg.interfaces import GenerationRecord, InMemoryRepository, Principal
from sealedpaper_vg.service import VerifiableGenerationService

ALL = frozenset({"vg:commit", "vg:generate", "vg:read", "vg:contribute", "vg:audit", "vg:audit-release"})


class Clock:
    def __init__(self):
        self.now = datetime.now(timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


class Harness:
    def __init__(self, session, **service_kwargs):
        self.contributor_key = Ed25519PrivateKey.generate()
        self.settings = Settings(secrets.token_bytes(32), Ed25519PrivateKey.generate(),
                                 {"contributor": crypto.public_key_hex(self.contributor_key)})
        self.repo = InMemoryRepository()
        self.repo.snapshots[("QB-DEMO", "1")] = sample_bank()
        self.repo.blueprints[("BP-DEMO", "1")] = sample_blueprint()
        self.clock = Clock()
        self.db = session
        self.svc = VerifiableGenerationService(session, self.repo, self.settings,
                                               clock=self.clock, **service_kwargs)
        self.creator = Principal("controller", ALL)
        self.contributor = Principal("contributor", ALL)
        self.auditor = Principal("auditor", ALL)

    def commitments(self):
        return (self.svc.commit_question_bank(self.creator, "QB-DEMO", "1"),
                self.svc.commit_blueprint(self.creator, "BP-DEMO", "1"))

    def publish(self, generation="GEN-1", paper="PAPER-1"):
        bank, bp = self.commitments()
        return self.svc.publish_randomness_commitment(
            self.creator, exam_id="EXAM-DEMO", paper_id=paper, generation_id=generation,
            bank_commitment_id=bank.id, blueprint_commitment_id=bp.id,
            release_not_before=self.clock() + timedelta(days=1))

    def signed(self, session_id, entropy):
        commitment = crypto.contributor_commitment(session_id, "contributor", entropy)
        return commitment, self.contributor_key.sign(
            crypto.contribution_message(session_id, "contributor", commitment)).hex()

    def contribute(self, session_id, entropy=None):
        entropy = entropy or secrets.token_bytes(32)
        self.svc.submit_entropy_commitment(self.contributor, session_id, *self.signed(session_id, entropy))
        return entropy

    def derived(self, generation="GEN-1", paper="PAPER-1"):
        s = self.publish(generation, paper)
        entropy = self.contribute(s.id)
        self.svc.reveal_contribution(self.contributor, s.id, entropy)
        return s, self.svc.derive_seed(self.creator, s.id)

    def record(self, generation="GEN-1", paper="PAPER-1", order=None):
        order = order or self.svc.generate_question_order(generation)
        self.repo.generations[generation] = GenerationRecord(generation, "EXAM-DEMO", paper, order)

    def full_run(self):
        self.session_row, self.seed_row = self.derived()
        self.record()
        return self.svc.create_manifest(self.creator, "GEN-1")

    def release(self):
        self.clock.advance(days=2)
        self.svc.release_for_audit(self.auditor, self.session_row.id)
