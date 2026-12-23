"""Submit one real commitment to the configured network (local node or Sepolia).

python -m scripts.example_submit      (run `alembic upgrade head` first)
"""
import json
import time
import uuid

from blockchain_audit.app import build_service
from blockchain_audit.commitments import manifest_hash
from blockchain_audit.config import Settings

settings = Settings.from_env()
service = build_service(settings)
print("Network:", "REAL SEPOLIA TESTNET" if settings.chain_id == 11155111 else "LOCAL (not Sepolia)")
print(service.chain.check_connection())
run = uuid.uuid4().hex[:12]
digest = lambda label: manifest_hash({"example": label, "run": run})
tx = service.register_paper("example", f"demo-{run}", "demo-exam", f"gen-{run}",
                            digest("bank"), digest("blueprint"), digest("manifest"),
                            int(time.time()) - 30)
while tx["status"] == "PENDING":
    time.sleep(6)
    tx = service.refresh(tx["tx_hash"])
print(json.dumps(tx, indent=2))
if settings.chain_id == 11155111:
    print("https://sepolia.etherscan.io/tx/" + tx["tx_hash"])
