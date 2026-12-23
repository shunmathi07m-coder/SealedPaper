"""Web3.py adapter. Everything that talks to the chain is here."""
import json

from web3 import Web3
from web3.exceptions import ContractLogicError, TransactionNotFound

from .audit import FIELDS
from .config import ALLOWED_CHAINS, ROOT

ABI_PATH = ROOT / "abi" / "SealedPaperAudit.json"
GETTERS = {"paper": "getPaper", "fingerprint": "getFingerprint",
           "distribution": "getDistribution", "security_event": "getSecurityEvent"}
# Order of values in each on-chain struct.
LAYOUT = {
    "paper": FIELDS["paper"] + ("recorded_at",),
    "fingerprint": FIELDS["fingerprint"],
    "distribution": FIELDS["distribution"],
    "security_event": FIELDS["security_event"],
}
EVENTS = ("PaperCommitted", "FingerprintAssigned", "FingerprintStatusChanged",
          "DistributionRecorded", "DistributionStatusChanged", "SecurityEventRecorded")


class ContractRejected(Exception):
    """The contract would revert; nothing was sent."""


class ChainError(Exception):
    """RPC or network configuration problem. Messages never include the RPC URL."""


def hexstr(value) -> str:
    return "0x" + bytes(value).hex()


class ChainClient:
    def __init__(self, rpc_url, chain_id, contract_address, private_key=None,
                 deploy_block=0, confirmations=1, log_chunk=5000):
        self.w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": 30}))
        self.chain_id, self.deploy_block = chain_id, deploy_block
        self.network = ALLOWED_CHAINS.get(chain_id, "unknown")
        self.confirmations, self.log_chunk = confirmations, log_chunk
        self.account = self.w3.eth.account.from_key(private_key) if private_key else None
        self.address = Web3.to_checksum_address(contract_address)
        self.contract = self.w3.eth.contract(address=self.address,
                                             abi=json.loads(ABI_PATH.read_text()))

    def check_connection(self) -> dict:
        try:
            chain_id = self.w3.eth.chain_id
            code = self.w3.eth.get_code(self.address)
            block = self.w3.eth.block_number
        except Exception as exc:
            raise ChainError(f"RPC unreachable ({type(exc).__name__})") from None
        if chain_id != self.chain_id:
            raise ChainError(f"RPC is on chain {chain_id}, expected {self.chain_id}")
        if not code:
            raise ChainError("no contract code at the configured address")
        return {"chain_id": chain_id, "block_number": block, "contract_address": self.address}

    def sign(self, function: str, args: list) -> dict:
        """Simulate, then sign without sending, so the hash can be persisted first."""
        self.check_connection()
        call = getattr(self.contract.functions, function)(*args)
        try:
            gas = call.estimate_gas({"from": self.account.address})
        except ContractLogicError as exc:
            raise ContractRejected(self._error_name(exc)) from None
        nonce = self.w3.eth.get_transaction_count(self.account.address, "pending")
        base = self.w3.eth.get_block("latest")["baseFeePerGas"]
        tip = self.w3.eth.max_priority_fee
        tx = call.build_transaction({
            "from": self.account.address, "nonce": nonce, "chainId": self.chain_id,
            "gas": gas * 12 // 10, "maxPriorityFeePerGas": tip, "maxFeePerGas": 2 * base + tip,
        })
        signed = self.account.sign_transaction(tx)
        return {"tx_hash": hexstr(signed.hash), "raw_tx": hexstr(signed.raw_transaction),
                "nonce": nonce, "sender": self.account.address}

    def _error_name(self, exc) -> str:
        data = getattr(exc, "data", None)
        if isinstance(data, str):
            for item in self.contract.abi:
                if item["type"] == "error":
                    sig = f"{item['name']}({','.join(i['type'] for i in item['inputs'])})"
                    if data.startswith(hexstr(Web3.keccak(text=sig))[:10]):
                        return item["name"]
        return "contract reverted"

    def broadcast(self, raw_tx: str):
        self.w3.eth.send_raw_transaction(raw_tx)

    def nonce_used(self, sender: str, nonce: int) -> bool:
        return self.w3.eth.get_transaction_count(sender, "latest") > nonce

    def receipt(self, tx_hash: str):
        try:
            r = self.w3.eth.get_transaction_receipt(tx_hash)
        except TransactionNotFound:
            return None
        head = self.w3.eth.block_number
        return {
            "status": r["status"], "block_number": r["blockNumber"],
            "block_hash": hexstr(r["blockHash"]), "gas_used": r["gasUsed"],
            "to": r["to"], "confirmations": max(0, head - r["blockNumber"] + 1),
            "block_timestamp": self.w3.eth.get_block(r["blockNumber"])["timestamp"],
        }

    def confirmed_block(self) -> int:
        return max(0, self.w3.eth.block_number - self.confirmations + 1)

    def get_record(self, kind: str, ref: str, block="latest"):
        values = getattr(self.contract.functions, GETTERS[kind])(ref).call(block_identifier=block)
        record = {k: hexstr(v) if isinstance(v, bytes) else v for k, v in zip(LAYOUT[kind], values)}
        empty = "0x" + "0" * 64
        key = "manifest_hash" if kind == "paper" else "paper_ref"
        return None if record[key] == empty else record

    def events(self, filters: dict, names=EVENTS, to_block=None) -> list:
        """Logs matching indexed filters, fetched in chunks to respect RPC range limits."""
        head = self.w3.eth.block_number if to_block is None else to_block
        out, times = [], {}
        for start in range(self.deploy_block, head + 1, self.log_chunk):
            end = min(start + self.log_chunk - 1, head)
            for name in names:
                logs = getattr(self.contract.events, name)().get_logs(
                    from_block=start, to_block=end, argument_filters=filters)
                for log in logs:
                    n = log["blockNumber"]
                    if n not in times:
                        times[n] = self.w3.eth.get_block(n)["timestamp"]
                    out.append({
                        "event": name, "block_number": n, "log_index": log["logIndex"],
                        "block_timestamp": times[n], "tx_hash": hexstr(log["transactionHash"]),
                        "args": {k: hexstr(v) if isinstance(v, bytes) else v
                                 for k, v in log["args"].items()},
                    })
        return sorted(out, key=lambda e: (e["block_number"], e["log_index"]))
