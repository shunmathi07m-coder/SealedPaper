"""Offline verifier: no database, server or network.

  python scripts/verify_bundle.py bundle.json --trust trust.json [--anchor HASH]
trust.json: {"server_public_key": "...", "contributor_keys": {"user": "..."}}
Exit code: 0 VERIFIED, 1 FAILED, 2 INCOMPLETE.
"""
import argparse
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from sealedpaper_vg.verification import TrustAnchors, verify_bundle  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("bundle")
    parser.add_argument("--trust", required=True, help="obtained independently of the bundle")
    parser.add_argument("--anchor", help="manifest hash you recorded at generation time")
    args = parser.parse_args(argv)
    bundle = json.loads(pathlib.Path(args.bundle).read_text(encoding="utf-8"))
    trust = json.loads(pathlib.Path(args.trust).read_text(encoding="utf-8"))
    report = verify_bundle(bundle, TrustAnchors(
        trust["server_public_key"], trust["contributor_keys"], expected_manifest_hash=args.anchor))
    print(json.dumps(report, indent=2))
    return {"VERIFIED": 0, "FAILED": 1, "INCOMPLETE": 2}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
