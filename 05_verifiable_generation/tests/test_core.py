import hashlib

import pytest

from sealedpaper_vg import crypto
from sealedpaper_vg.canonical import canonical_bytes, hash_json, normalise_snapshot
from sealedpaper_vg.devdata import sample_bank, sample_blueprint
from sealedpaper_vg.engine import GenerationSeed, ReferenceEngine
from sealedpaper_vg.errors import VGError


def test_canonicalisation_is_deterministic_and_utf8():
    assert canonical_bytes({"b": 1, "a": {"d": "é", "c": 2.0}}) == '{"a":{"c":2,"d":"é"},"b":1}'.encode()
    assert hash_json({"x": 1, "y": 2}) == hash_json({"y": 2, "x": 1})


def test_non_canonical_values_rejected():
    for bad in (float("nan"), float("inf"), 2**60, object()):
        with pytest.raises(VGError):
            canonical_bytes({"v": bad})


def test_sha256_commitment():
    assert hash_json({"a": 1}) == hashlib.sha256(b'{"a":1}').hexdigest()


def test_snapshot_row_order_is_irrelevant_but_content_is_not():
    bank = sample_bank()
    shuffled = {**bank, "questions": list(reversed(bank["questions"]))}
    assert hash_json(normalise_snapshot(shuffled)) == hash_json(normalise_snapshot(bank))
    shuffled["questions"][0] = {**shuffled["questions"][0], "text": "changed"}
    assert hash_json(normalise_snapshot(shuffled)) != hash_json(normalise_snapshot(bank))


def test_duplicate_question_ids_rejected():
    bank = sample_bank()
    bank["questions"].append(bank["questions"][0])
    with pytest.raises(VGError):
        normalise_snapshot(bank)


def test_seed_derivation_known_answer_and_input_separation():
    """Fixed NON-SECRET test vector, so other implementations can check themselves."""
    args = dict(context_hash="11" * 32, generation_id="GEN-KAT", server_secret=b"\x01" * 32,
                contributor_entropy=b"\x02" * 32, external_entropy=None)
    seed = crypto.derive_seed(**args)
    assert seed.hex() == KAT
    for change in (dict(context_hash="12" * 32), dict(generation_id="X"),
                   dict(server_secret=b"\x03" * 32), dict(contributor_entropy=b"\x03" * 32),
                   dict(external_entropy=b"\x04" * 32)):
        assert crypto.derive_seed(**{**args, **change}) != seed


KAT = "8e230b1943b4ca75409e25d87d8a4052e7b3cef402b860de3518c9cfcf5208f1"


def test_reference_engine_reproducible_and_conformant():
    engine, bank, bp = ReferenceEngine(), sample_bank(), sample_blueprint()
    seed = GenerationSeed("s", "g", b"\x07" * 32)
    order = engine.generate(bank, bp, seed)
    assert order == engine.generate(bank, bp, seed)
    assert order != engine.generate(bank, bp, GenerationSeed("s", "g", b"\x08" * 32))
    assert engine.conforms(bank, bp, order) is None
    assert engine.conforms(bank, bp, order[:-1])
    assert engine.conforms(bank, bp, [order[0]] * len(order))
    assert "07" * 8 not in repr(seed) and "\\x07" not in repr(seed)


def test_unsatisfiable_blueprint():
    bp = sample_blueprint()
    bp["sections"][0]["count"] = 1000
    with pytest.raises(VGError):
        ReferenceEngine().generate(sample_bank(), bp, GenerationSeed("s", "g", b"\x00" * 32))
