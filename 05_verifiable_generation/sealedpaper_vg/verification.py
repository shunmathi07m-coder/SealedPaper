"""Pure verification: no database, no server secrets, no network.

`verify_bundle(bundle, trust)` is used by both the API service and the offline
CLI. `trust` MUST come from the auditor's own records, never from the bundle.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from . import crypto
from .canonical import canonical_bytes, hash_json, normalise_snapshot
from .engine import DEFAULT_ENGINES, GenerationSeed, PaperEngine
from .sources import IndependentRandomnessSource

MANIFEST_FIELDS = (
    "paper_id", "generation_id", "exam_id", "question_bank_id", "question_bank_version",
    "question_bank_hash", "blueprint_id", "blueprint_version", "blueprint_hash",
    "randomness_protocol", "randomness_commitments", "randomness_source", "seed_commitment",
    "generation_algorithm_version", "selected_question_ids", "question_order",
    "generation_timestamp", "manifest_hash")


@dataclass
class TrustAnchors:
    server_public_key: str
    contributor_keys: dict[str, str]
    engines: dict[str, PaperEngine] = field(default_factory=lambda: dict(DEFAULT_ENGINES))
    external_sources: dict[str, IndependentRandomnessSource] = field(default_factory=dict)
    expected_manifest_hash: str | None = None  # externally anchored copy, if the auditor has one


class Missing(Exception):
    pass


class Failed(Exception):
    pass


def manifest_digest(manifest: dict) -> str:
    return hash_json({k: v for k, v in manifest.items() if k != "manifest_hash"})


def context_from_manifest(m: dict) -> dict:
    """Rebuild the context fixed before randomness was published."""
    rc = m["randomness_commitments"]
    external = m["randomness_source"]["external"]
    return {
        "session_id": rc["session_id"], "attempt_number": rc["attempt_number"],
        "exam_id": m["exam_id"], "paper_id": m["paper_id"], "generation_id": m["generation_id"],
        "question_bank_id": m["question_bank_id"],
        "question_bank_version": m["question_bank_version"],
        "question_bank_hash": m["question_bank_hash"],
        "blueprint_id": m["blueprint_id"], "blueprint_version": m["blueprint_version"],
        "blueprint_hash": m["blueprint_hash"],
        "generation_algorithm_version": m["generation_algorithm_version"],
        "release_not_before": rc["release_not_before"],
        "external_source_id": external["source_id"] if external else None,
    }


def _need(container: dict, key: str, label: str | None = None):
    value = container.get(key) if isinstance(container, dict) else None
    if value is None:
        raise Missing(f"{label or key} is not available")
    return value


def _ensure(condition: bool, message: str):
    if not condition:
        raise Failed(message)


def verify_bundle(bundle: dict, trust: TrustAnchors,
                  extra_checks: dict[str, Callable[[], None]] | None = None) -> dict:
    checks: list[dict] = []
    state: dict = {}

    def run(name: str, fn: Callable[[], None]):
        try:
            fn()
            result, why = "PASS", None
        except Missing as exc:
            result, why = "MISSING", str(exc)
        except Failed as exc:
            result, why = "FAIL", str(exc)
        except Exception as exc:  # malformed evidence must never pass
            result, why = "FAIL", f"evidence is malformed ({type(exc).__name__})"
        checks.append({"check": name, "result": result, "explanation": why})

    manifest = bundle.get("manifest") or {}
    reveals = bundle.get("reveals") or {}

    def m():
        if not manifest:
            raise Missing("proof manifest is not available")
        absent = [k for k in MANIFEST_FIELDS if k not in manifest]
        if absent:
            raise Missing(f"manifest lacks: {', '.join(absent)}")
        return manifest

    def integrity():
        _ensure(manifest_digest(m()) == manifest["manifest_hash"], "manifest_hash does not match content")

    def signature():
        sig = _need(bundle, "manifest_signature")
        _ensure(crypto.verify_signature(trust.server_public_key, sig, bytes.fromhex(m()["manifest_hash"])),
                "server signature is invalid for this manifest hash")

    def anchored():
        _ensure(m()["manifest_hash"] == trust.expected_manifest_hash,
                "manifest_hash differs from the externally recorded value")

    def bank():
        snapshot = normalise_snapshot(_need(bundle, "question_bank", "original question bank snapshot"))
        _ensure(hash_json(snapshot) == m()["question_bank_hash"], "question bank differs from commitment")
        _ensure(snapshot.get("question_bank_id") == manifest["question_bank_id"]
                and snapshot.get("version") == manifest["question_bank_version"], "bank id/version mismatch")
        state["bank"] = snapshot

    def blueprint():
        bp = _need(bundle, "blueprint", "original blueprint")
        _ensure(hash_json(bp) == m()["blueprint_hash"], "blueprint differs from commitment")
        _ensure(bp.get("blueprint_id") == manifest["blueprint_id"]
                and bp.get("version") == manifest["blueprint_version"]
                and bp.get("exam_id") == manifest["exam_id"], "blueprint id/version/exam mismatch")
        state["blueprint"] = bp

    def server():
        secret = bytes.fromhex(_need(reveals, "server_secret", "server reveal (audit release)"))
        state["context_hash"] = hash_json(context_from_manifest(m()))
        _ensure(crypto.server_commitment(state["context_hash"], secret)
                == manifest["randomness_commitments"]["server"],
                "server reveal does not match the published commitment and context")
        state["server"] = secret

    def contributor():
        entropy = bytes.fromhex(_need(reveals, "contributor_entropy", "contributor reveal"))
        rc = m()["randomness_commitments"]
        c = rc["contributor"]
        _ensure(crypto.contributor_commitment(rc["session_id"], c["contributor_id"], entropy)
                == c["commitment"], "contributor reveal does not match commitment")
        state["contributor"] = entropy

    def contributor_signature():
        rc = m()["randomness_commitments"]
        c = rc["contributor"]
        key = _need(trust.contributor_keys, c["contributor_id"], "trusted contributor public key")
        _ensure(crypto.verify_signature(key, c["signature"], crypto.contribution_message(
            rc["session_id"], c["contributor_id"], c["commitment"])), "contributor signature is invalid")

    def external():
        info = m()["randomness_source"]["external"]
        if info is None:
            state["external"] = None
            return
        source = _need(trust.external_sources, info["source_id"], "verifier for the external source")
        value = bytes.fromhex(_need(reveals, "external_value", "external randomness value"))
        proof = _need(reveals, "external_proof", "external randomness proof")
        _ensure(source.verify(hash_json(context_from_manifest(manifest)), value, proof),
                "external randomness proof is invalid")
        state["external"] = value

    def derivation():
        for key in ("server", "contributor", "external", "context_hash"):
            if key not in state:
                raise Missing("seed cannot be derived: a randomness input is missing or invalid")
        state["seed"] = crypto.derive_seed(
            context_hash=state["context_hash"], generation_id=m()["generation_id"],
            server_secret=state["server"], contributor_entropy=state["contributor"],
            external_entropy=state["external"])

    def commitment():
        seed = _need(state, "seed", "derived seed")
        _ensure(crypto.seed_commitment(m()["generation_id"], seed) == manifest["seed_commitment"],
                "derived seed does not match the seed commitment")

    def membership():
        snapshot = _need(state, "bank", "verified question bank")
        ids = {q["question_id"] for q in snapshot["questions"]}
        order, selected = m()["question_order"], manifest["selected_question_ids"]
        _ensure(set(order) <= ids and set(selected) <= ids, "a selected question is not in the committed bank")
        _ensure(selected == sorted(order), "selected_question_ids disagrees with question_order")

    def engine() -> PaperEngine:
        return _need(trust.engines, m()["generation_algorithm_version"], "generation engine for this version")

    def conformance():
        reason = engine().conforms(_need(state, "bank", "verified question bank"),
                                   _need(state, "blueprint", "verified blueprint"), m()["question_order"])
        _ensure(reason is None, reason or "")

    def reproduction():
        seed = GenerationSeed("audit", m()["generation_id"], _need(state, "seed", "derived seed"))
        expected = engine().generate(_need(state, "bank", "verified question bank"),
                                     _need(state, "blueprint", "verified blueprint"), seed)
        _ensure(expected == manifest["question_order"], "question order cannot be reproduced from the seed")

    def delivered():
        order = _need(bundle, "delivered_question_order", "delivered paper")
        _ensure(order == m()["question_order"], "delivered paper differs from the manifest")

    for name, fn in [
        ("manifest_hash", integrity), ("manifest_signature", signature),
        ("question_bank_commitment", bank), ("blueprint_commitment", blueprint),
        ("server_randomness_reveal", server), ("contributor_randomness_reveal", contributor),
        ("contributor_signature", contributor_signature), ("external_randomness", external),
        ("seed_derivation", derivation), ("seed_commitment", commitment),
        ("questions_in_committed_bank", membership), ("blueprint_conformance", conformance),
        ("question_order_reproduction", reproduction), ("delivered_paper", delivered),
    ]:
        run(name, fn)
    if trust.expected_manifest_hash:
        run("anchored_manifest_hash", anchored)
    for name, fn in (extra_checks or {}).items():
        run(name, fn)

    failed = [c for c in checks if c["result"] != "PASS"]
    results = {c["result"] for c in checks}
    status = "FAILED" if "FAIL" in results else "INCOMPLETE" if "MISSING" in results else "VERIFIED"
    return {
        "status": status, "verified": status == "VERIFIED",
        "generation_id": manifest.get("generation_id"),
        "checks": checks, "failed_checks": [c["check"] for c in failed],
        "explanations": [f"{c['check']}: {c['explanation']}" for c in failed],
        "hashes": {k: manifest.get(k) for k in
                   ("manifest_hash", "question_bank_hash", "blueprint_hash", "seed_commitment")},
        "randomness_source": manifest.get("randomness_source"),
        "verified_at": datetime.now(timezone.utc).isoformat(),
    }
