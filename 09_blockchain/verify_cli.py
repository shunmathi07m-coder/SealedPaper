"""Independent auditor check: chain + manifest file only. No database, private key or backend.

python verify_cli.py --rpc URL --chain-id 11155111 --contract 0x.. --paper-ref 0x.. --manifest m.json
"""
import argparse
import json
import sys

from blockchain_audit.client import ChainClient
from blockchain_audit.commitments import manifest_hash

a = argparse.ArgumentParser()
for name in ("--rpc", "--contract", "--paper-ref", "--manifest"):
    a.add_argument(name, required=True)
a.add_argument("--chain-id", type=int, required=True)
a.add_argument("--confirmations", type=int, default=3)
a.add_argument("--deploy-block", type=int, default=0)
args = a.parse_args()

chain = ChainClient(args.rpc, args.chain_id, args.contract,
                    deploy_block=args.deploy_block, confirmations=args.confirmations)
chain.check_connection()
block = chain.confirmed_block()
record = chain.get_record("paper", args.paper_ref, block)
with open(args.manifest, encoding="utf-8") as fh:
    computed = manifest_hash(json.load(fh))
result = "MISSING_ON_CHAIN" if not record else \
    "VERIFIED" if record["manifest_hash"] == computed else "MISMATCH"
print(json.dumps({"result": result, "computed_manifest_hash": computed, "on_chain": record,
                  "verified_at_block": block,
                  "events": chain.events({"paperRef": args.paper_ref}, to_block=block)}, indent=2))
sys.exit(0 if result == "VERIFIED" else 1)
