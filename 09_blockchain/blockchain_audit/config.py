import json
import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ALLOWED_CHAINS = {31337: "local", 11155111: "sepolia"}


@dataclass(frozen=True)
class Settings:
    database_url: str
    rpc_url: str
    chain_id: int
    contract_address: str
    private_key: str
    reference_pepper: str
    deploy_block: int = 0
    confirmations: int = 1
    log_chunk: int = 5000

    def __repr__(self):  # never leak keys, RPC credentials or the pepper into logs
        return f"Settings(chain_id={self.chain_id}, contract={self.contract_address})"

    @property
    def network(self) -> str:
        return ALLOWED_CHAINS[self.chain_id]

    @classmethod
    def from_env(cls, env=None):
        env = os.environ if env is None else env
        chain_id = int(env.get("CHAIN_ID") or 31337)
        if chain_id not in ALLOWED_CHAINS:
            raise ValueError("CHAIN_ID must be 31337 (local) or 11155111 (Sepolia)")
        local = chain_id == 31337
        path = Path(env.get("DEPLOYMENT_FILE")
                    or ROOT / "deployments" / ("localhost.json" if local else "sepolia.json"))
        dep = json.loads(path.read_text()) if path.exists() else {}
        if dep and dep.get("chainId") != chain_id:
            raise ValueError("deployment file is for a different chain")
        address = env.get("CONTRACT_ADDRESS") or dep.get("address")
        if not address:
            raise ValueError("set CONTRACT_ADDRESS or deploy the contract first")
        return cls(
            database_url=env["DATABASE_URL"],
            rpc_url=(env.get("LOCAL_RPC_URL") or "http://127.0.0.1:8545") if local else env["SEPOLIA_RPC_URL"],
            chain_id=chain_id,
            contract_address=address,
            private_key=env["BACKEND_PRIVATE_KEY"],
            reference_pepper=env["REFERENCE_PEPPER"],
            deploy_block=int(env.get("DEPLOY_BLOCK") or dep.get("deployBlock") or 0),
            confirmations=max(1, int(env.get("CONFIRMATIONS") or (1 if local else 3))),
            log_chunk=int(env.get("LOG_CHUNK") or 5000),
        )
