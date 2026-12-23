"""LOCAL chain integration tests (never Sepolia).

Requires `npx hardhat compile` and a running `npx hardhat node`.
Set TEST_DATABASE_URL to run against a disposable PostgreSQL database instead of SQLite.
"""
import json
import os
import time

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import select
from web3 import Web3

from blockchain_audit import models as m
from blockchain_audit.app import create_app
from blockchain_audit.auth import Principal, get_principal
from blockchain_audit.client import ContractRejected
from blockchain_audit.commitments import manifest_hash
from blockchain_audit.config import ROOT, Settings

RPC = os.environ.get("LOCAL_RPC_URL", "http://127.0.0.1:8545")
H = lambda label: manifest_hash({"v": label})


@pytest.fixture
def env(tmp_path):
    w3 = Web3(Web3.HTTPProvider(RPC))
    artifact = ROOT / "artifacts/contracts/SealedPaperAudit.sol/SealedPaperAudit.json"
    if not w3.is_connected() or not artifact.exists():
        pytest.skip("needs a compiled contract and a running Hardhat node")
    assert w3.eth.chain_id == 31337, "integration tests only run on a local chain"
    art = json.loads(artifact.read_text())
    admin = w3.eth.accounts[0]
    signer = w3.eth.account.create()  # throwaway key, funded locally
    w3.eth.wait_for_transaction_receipt(w3.eth.send_transaction(
        {"from": admin, "to": signer.address, "value": w3.to_wei(10, "ether")}))
    factory = w3.eth.contract(abi=art["abi"], bytecode=art["bytecode"])
    receipt = w3.eth.wait_for_transaction_receipt(factory.constructor(admin).transact({"from": admin}))
    contract = w3.eth.contract(address=receipt["contractAddress"], abi=art["abi"])
    for role in ("REGISTRAR_ROLE", "DISTRIBUTOR_ROLE", "SECURITY_ROLE"):
        w3.eth.wait_for_transaction_receipt(contract.functions.grantRole(
            getattr(contract.functions, role)().call(), signer.address).transact({"from": admin}))

    url = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{tmp_path}/t.db")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    app = create_app(Settings(url, RPC, 31337, contract.address, signer.key.hex(), "p" * 40,
                              deploy_block=receipt["blockNumber"]))
    app.dependency_overrides[get_principal] = lambda: Principal("1", frozenset({"admin"}))
    yield {"app": app, "http": TestClient(app), "svc": app.state.audit_service,
           "contract": contract, "admin": admin, "w3": w3}
    command.downgrade(cfg, "base")


def paper(**over):
    return {"paper_id": "p1", "exam_id": "e1", "generation_id": "g1",
            "question_bank_hash": H("q"), "blueprint_hash": H("b"), "manifest_hash": H("m"),
            "generated_at": int(time.time()) - 60} | over


def test_full_lifecycle_and_report(env):
    http, now = env["http"], int(time.time()) - 60
    r = http.post("/blockchain/papers", json=paper())
    assert r.status_code == 200 and r.json()["status"] == "CONFIRMED"
    assert r.json()["block_number"] > 0
    assert http.get(f"/blockchain/transactions/{r.json()['tx_hash']}").json()["status"] == "CONFIRMED"
    for url, body in (
        ("fingerprints", {"paper_id": "p1", "fingerprint_id": "f1", "centre_id": "c1",
                          "fingerprint_hash": H("f"), "assigned_at": now}),
        ("distributions", {"paper_id": "p1", "distribution_id": "d1", "centre_id": "c1",
                           "event_hash": H("d"), "distributed_at": now}),
        ("events", {"paper_id": "p1", "event_id": "ev1", "kind": "leak_investigated",
                    "data_hash": H("ev"), "occurred_at": now}),
        ("distributions/d1/status", {"status": "delivered"}),
        ("fingerprints/f1/revoke", None),
    ):
        res = http.post(f"/blockchain/{url}", json=body)
        assert res.status_code == 200, res.text
    report = http.get("/blockchain/reports/p1").json()
    assert report["overall_result"] == "PASS", report
    assert len(report["events"]) == 6
    assert http.get("/blockchain/verify/distribution/d1").json()["result"] == "VERIFIED"
    assert len(http.get("/blockchain/exams/e1/history").json()["papers"]) == 1


def test_tampering_and_deleted_rows_detected(env):
    http, svc = env["http"], env["svc"]
    http.post("/blockchain/papers", json=paper())
    bad = http.post("/blockchain/verify/paper", json={"paper_id": "p1", "manifest_hash": H("other")})
    assert bad.json()["overall_result"] == "FAIL"
    with svc.sessions() as s:
        row = s.scalars(select(m.PaperCommitment)).one()
        row.manifest_hash = H("tampered")
        s.commit()
    finding = http.get("/blockchain/reports/p1").json()["findings"][0]
    assert finding["result"] == "MISMATCH" and finding["mismatched_fields"] == ["manifest_hash"]
    with svc.sessions() as s:
        s.delete(s.scalars(select(m.PaperCommitment)).one())
        s.commit()
    assert http.get("/blockchain/reports/p1").json()["findings"][0]["result"] == "MISSING_OFF_CHAIN"


def test_duplicates_and_invalid_input(env):
    http, body = env["http"], paper()
    first = http.post("/blockchain/papers", json=body).json()
    assert http.post("/blockchain/papers", json=body).json()["tx_hash"] == first["tx_hash"]
    assert http.post("/blockchain/papers", json=body | {"manifest_hash": H("x")}).status_code == 409
    assert http.post("/blockchain/papers", json=paper(paper_id="p2")).status_code == 409
    assert http.post("/blockchain/papers", json=paper(manifest_hash="0x12")).status_code == 422
    with pytest.raises(ContractRejected):
        env["svc"].chain.sign("revokeFingerprint", [H("none")])


def test_roles(env):
    app, http = env["app"], env["http"]
    app.dependency_overrides[get_principal] = lambda: Principal("2", frozenset({"auditor"}))
    assert http.post("/blockchain/papers", json=paper()).status_code == 403
    app.dependency_overrides.clear()
    assert http.get("/blockchain/reports/p1").status_code == 401


def test_pause_blocks_submission(env):
    w3 = env["w3"]
    w3.eth.wait_for_transaction_receipt(env["contract"].functions.pause().transact({"from": env["admin"]}))
    res = env["http"].post("/blockchain/papers", json=paper())
    assert res.status_code == 409 and "EnforcedPause" in res.json()["detail"]


def test_not_confirmed_until_enough_blocks(env):
    env["svc"].chain.confirmations = 3
    res = env["http"].post("/blockchain/papers", json=paper())
    assert res.status_code == 202 and res.json()["status"] == "PENDING"
    env["w3"].provider.make_request("hardhat_mine", ["0x3"])
    done = env["http"].get(f"/blockchain/transactions/{res.json()['tx_hash']}").json()
    assert done["status"] == "CONFIRMED"
