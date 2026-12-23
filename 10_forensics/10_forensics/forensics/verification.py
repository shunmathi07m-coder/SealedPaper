"""Compare local manifest hashes with on-chain records."""
from __future__ import annotations

from .domain import Assignment, RECORD_TYPES, normalise_hash


def verify_commitments(assignment: Assignment, chain, min_confirmations: int,
                       tx_checker=None) -> list[dict]:
    results = []
    by_type = {t: [c for c in assignment.commitments if c.record_type == t] for t in RECORD_TYPES}
    for record_type, commitments in by_type.items():
        if not commitments:
            results.append(_row(record_type, None, "NOT_CHECKED", "no local hash was supplied"))
        for c in commitments:
            results.append(_verify_one(c, chain, min_confirmations, tx_checker))
    return results


def _row(record_type, reference_id, status, detail, expected=None, record=None) -> dict:
    return {"record_type": record_type, "reference_id": reference_id, "status": status,
            "detail": detail, "expected_sha256": expected,
            "chain_sha256": record.sha256 if record else None,
            "tx_hash": record.tx_hash if record else None,
            "confirmations": record.confirmations if record else None,
            "block_number": record.block_number if record else None}


def _verify_one(c, chain, min_confirmations, tx_checker) -> dict:
    args = (c.record_type, c.reference_id)
    if chain is None:
        return _row(*args, "NOT_CHECKED", "blockchain module is not configured", c.expected_sha256)
    try:
        record = chain.get_record(c.record_type, c.reference_id)
    except Exception as exc:
        return _row(*args, "ERROR", f"lookup failed ({type(exc).__name__})", c.expected_sha256)
    if record is None:
        return _row(*args, "MISSING", "no on-chain record", c.expected_sha256)
    rest = (c.expected_sha256, record)
    if normalise_hash(record.sha256) != normalise_hash(c.expected_sha256):
        return _row(*args, "MISMATCH", "on-chain hash differs from local hash", *rest)
    if not record.tx_hash or (record.confirmations or 0) < min_confirmations:
        return _row(*args, "UNCONFIRMED",
                    f"hash matches but fewer than {min_confirmations} confirmations", *rest)
    if tx_checker:
        try:
            confirmations = tx_checker(record.tx_hash)
        except Exception as exc:
            return _row(*args, "ERROR", f"RPC check failed ({type(exc).__name__})", *rest)
        if confirmations is None or confirmations < min_confirmations:
            return _row(*args, "UNCONFIRMED", "RPC node does not confirm the transaction", *rest)
    return _row(*args, "VERIFIED", "hash matches a confirmed record", *rest)


def web3_tx_checker(rpc_url: str):
    """Optional independent check that a transaction succeeded, using Web3.py.

    It confirms the transaction only; that it holds the hash is Account 9's claim.
    """
    from web3 import Web3

    w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 10}))

    def confirmations(tx_hash: str):
        receipt = w3.eth.get_transaction_receipt(tx_hash)
        if receipt is None or receipt["status"] != 1:
            return None
        return w3.eth.block_number - receipt["blockNumber"] + 1

    return confirmations
