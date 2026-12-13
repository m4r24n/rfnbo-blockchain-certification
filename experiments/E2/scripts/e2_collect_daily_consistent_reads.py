#!/usr/bin/env python3
"""E2 journal experiment: 10 distinct, receipt-confirmed issuance/revocation pairs/day.
Run on 3 different UTC dates with --day 1, --day 2, --day 3.
Uses frozen E1 eligibility inputs; measures on-chain transactions and direct reads.
NOTE: Direct contract measurements, NOT HTTP/FastAPI end-to-end latency.
NOTE: CID is synthetic and not uploaded/pinned to IPFS.
"""
from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from web3 import Web3
from e1_runtime import gate

CONTRACT_ADDRESS = "0x90D2F55ce7090211bF589403cFdaD66CC2735F36"
EXPECTED_SENDER = "0x7623884bE7F1677b57C0441b74842c819E1bA623"
CHAIN_ID = 11155111
SOURCE_SHA256 = "9cad74a9db786de18cfa8bbd092b4cb089427c72896eb17d80baaad857d358f3"
PAIRS_PER_DAY = 10
REASON = "E2 controlled lifecycle benchmark"
RESULT_DIR = Path("e2_results")
TX_FIELDS = ["day", "date_utc", "operation", "batch_id", "certificate_id", "timestamp_utc",
             "tx_hash", "nonce", "block_number", "receipt_status", "gas_used", "effective_gas_price_wei",
             "build_sign_ms", "submission_ms", "receipt_wait_ms", "send_to_receipt_ms", "total_ms"]
READ_FIELDS = ["day", "date_utc", "operation", "batch_id", "certificate_id", "timestamp_utc", "elapsed_ms", "result"]


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_row(path: Path, fields: list[str], row: dict):
    path.parent.mkdir(exist_ok=True)
    needs_header = not path.exists() or path.stat().st_size == 0
    with path.open("a", newline="", encoding="utf-8") as f:
        out = csv.DictWriter(f, fieldnames=fields)
        if needs_header:
            out.writeheader()
        out.writerow(row)
        f.flush()
        os.fsync(f.fileno())


def existing_rows(path: Path):
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def cid_for_batch(batch_id: str, intensity: int) -> str:
    # A syntactically valid CIDv1 (raw, sha2-256) for a controlled synthetic payload.
    # The underlying bytes are deliberately NOT uploaded to IPFS. Do not claim evidence availability.
    payload = json.dumps({"purpose": "E2 research benchmark, not regulatory certification",
                          "batch_id": batch_id, "carbon_intensity_milli": intensity},
                         sort_keys=True, separators=(",", ":")).encode()
    cid_binary = bytes([0x01, 0x55, 0x12, 0x20]) + hashlib.sha256(payload).digest()
    return "b" + base64.b32encode(cid_binary).decode().lower().rstrip("=")


def timed_read(day, batch_id, cert_id, name, fn):
    # Retry temporary RPC block-read failures.
    for attempt in range(1, 9):
        start = time.perf_counter_ns()
        try:
            val = fn()
            elapsed = (time.perf_counter_ns() - start) / 1_000_000
            break
        except Exception as exc:
            if "block not found" not in str(exc).lower():
                raise
            failed_ms = (time.perf_counter_ns() - start) / 1_000_000
            add_row(RESULT_DIR / "e2_reads.csv", READ_FIELDS, {
                "day": day,
                "date_utc": datetime.now(timezone.utc).date().isoformat(),
                "operation": name + "_rpc_error",
                "batch_id": batch_id,
                "certificate_id": cert_id,
                "timestamp_utc": utc_now(),
                "elapsed_ms": f"{failed_ms:.6f}",
                "result": "block not found"
            })
            if attempt == 8:
                raise
            print(f"RPC block unavailable; retry {attempt}/7")
            time.sleep(3)
    add_row(RESULT_DIR / "e2_reads.csv", READ_FIELDS, {
        "day": day, "date_utc": datetime.now(timezone.utc).date().isoformat(),
        "operation": name, "batch_id": batch_id, "certificate_id": cert_id,
        "timestamp_utc": utc_now(), "elapsed_ms": f"{elapsed:.6f}",
        "result": str(val)[:100]})
    return val


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", type=int, choices=[1, 2, 3], required=True,
                        help="1, 2, or 3 on separate UTC calendar days")
    parser.add_argument("--execute", action="store_true", help="Authorize 20 Sepolia transactions per day")
    args = parser.parse_args()

    if Path.cwd().name != "backend":
        sys.exit("Run from h2-traceability-e1/backend (the directory with .env and contract_abi.json).")
    load_dotenv(".env")
    path = Path("../smart_contracts/contracts/CertificateManagerE7.sol")
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != SOURCE_SHA256:
        sys.exit("STOP: Frozen E7 Solidity SHA256 mismatch.")
    if not Path("contract_abi.json").is_file():
        sys.exit("STOP: Missing contract_abi.json")
    artifact = json.loads(Path("contract_abi.json").read_text())
    abi = artifact["abi"] if isinstance(artifact, dict) else artifact
    configured_contract = Web3.to_checksum_address(os.getenv("CONTRACT_ADDRESS", ""))
    if configured_contract != Web3.to_checksum_address(CONTRACT_ADDRESS):
        sys.exit("STOP: Backend is not configured for the frozen E7 contract.")

    rpc = os.getenv("RPC_URL")
    key = os.getenv("PRIVATE_KEY")
    if not rpc or not key:
        sys.exit("STOP: RPC_URL or PRIVATE_KEY not configured. Do not share these values.")
    w3 = Web3(Web3.HTTPProvider(rpc, request_kwargs={"timeout": 45}))
    if not w3.is_connected() or w3.eth.chain_id != CHAIN_ID:
        sys.exit("STOP: RPC not connected to Sepolia (11155111).")
    signer = w3.eth.account.from_key(key)
    if signer.address.lower() != EXPECTED_SENDER.lower():
        sys.exit("STOP: Signer is not the assigned E7 certifier. Do not share your key.")
    if os.getenv("ACCOUNT_ADDRESS", "").lower() != signer.address.lower():
        sys.exit("STOP: ACCOUNT_ADDRESS does not match local transaction signer.")
    contract = w3.eth.contract(address=configured_contract, abi=abi)
    if not w3.eth.get_code(configured_contract):
        sys.exit("STOP: Contract bytecode absent.")
    role = contract.functions.CERTIFIER_ROLE().call()
    if not contract.functions.hasRole(role, signer.address).call():
        sys.exit("STOP: Sender lacks CERTIFIER_ROLE.")

    eligible = []
    for b in sorted(gate.list_batches(), key=lambda x: x["batch_id"]):
        assessed = gate.evaluate(b["batch_id"])
        if assessed["eligible"]:
            eligible.append((b["batch_id"], int(assessed["carbon_intensity_milli_gco2eq_mj"])))
    if len(eligible) < 30:
        sys.exit("STOP: Fewer than 30 E1-eligible research batches.")
    chosen = eligible[(args.day - 1) * PAIRS_PER_DAY:args.day * PAIRS_PER_DAY]
    if any(ci > 28200 or ci < 0 for _, ci in chosen):
        sys.exit("STOP: Selected intensity exceeds E7 contract boundary.")

    today = datetime.now(timezone.utc).date().isoformat()
    tx_path = RESULT_DIR / "e2_transactions.csv"
    previous = existing_rows(tx_path)
    for row in previous:
        other_day = int(row["day"])
        if other_day != args.day and row["date_utc"] == today:
            sys.exit("STOP: Another E2 day slot already ran today in UTC. Use a different UTC date.")
        if other_day == args.day and row["date_utc"] != today:
            sys.exit("STOP: This day slot began on another UTC date; resolve unfinished records before continuing.")
    print(f"E2 DAY {args.day}/3 | UTC {today} | E7 {configured_contract}")
    print(f"Eligible E1 samples: {len(chosen)} | 10 issuance + 10 revocation transactions")
    print("Scope: direct blockchain send-to-receipt and direct RPC read timings; not API latency.")
    print("Evidence CID: synthetic and not pinned to IPFS; not legal RFNBO certification.")
    if not args.execute:
        print("PREVIEW ONLY. To send 20 Sepolia transactions, rerun with --execute.")
        return

    completed = {(row["operation"], row["certificate_id"]) for row in previous
                 if int(row.get("receipt_status") or 0) == 1}
    journal_path = RESULT_DIR / "e2_submissions.jsonl"
    if journal_path.exists():
        for entry in journal_path.read_text(encoding="utf-8").splitlines():
            j = json.loads(entry)
            if (j["operation"], j["certificate_id"]) not in completed:
                failed_rows = [r for r in previous
                               if r["tx_hash"].lower() == j["tx_hash"].lower()
                               and r["operation"] == j["operation"]
                               and r["certificate_id"] == j["certificate_id"]
                               and int(r["receipt_status"]) == 0]
                if len(failed_rows) == 1:
                    receipt = w3.eth.get_transaction_receipt(j["tx_hash"])
                    if int(receipt.status) == 0 and int(receipt.gasUsed) == int(failed_rows[0]["gas_used"]):
                        print(f"Recorded failed transaction verified; will retry {j['certificate_id']} safely.")
                        continue
                sys.exit("STOP: A previously submitted transaction lacks a recorded confirmed result: "
                         + j["tx_hash"] + ". Inspect its receipt before any new transactions.")
    def confirmed_receipt_block(operation, certificate_id):
        """Pin each state read to the successful operation's receipt block.

        A load-balanced RPC can serve `latest` calls from a node behind a receipt
        just returned by another node. Using the receipt block prevents that race.
        """
        matches = [r for r in existing_rows(tx_path)
                   if r["operation"] == operation
                   and r["certificate_id"] == certificate_id
                   and int(r.get("receipt_status") or 0) == 1]
        if len(matches) != 1:
            sys.exit(f"STOP: Expected exactly one confirmed {operation} receipt for {certificate_id}; "
                     f"found {len(matches)}. No further transactions sent.")
        return int(matches[0]["block_number"])

    # Resolve any completed revocations BEFORE allowing another transaction.
    # This is essential when resuming a partially completed run.
    for prior_batch_id, _ in chosen:
        prior_cert_id = "E2-" + prior_batch_id
        if ("revocation", prior_cert_id) in completed:
            prior_block = confirmed_receipt_block("revocation", prior_cert_id)
            try:
                value = contract.functions.isValid(prior_cert_id).call(block_identifier=prior_block)
                details = contract.functions.getCertificate(prior_cert_id).call(block_identifier=prior_block)
            except Exception as exc:
                sys.exit(f"STOP: Cannot read confirmed block {prior_block} for {prior_cert_id}: "
                         f"{type(exc).__name__}: {str(exc)[:160]}. No new transactions sent.")
            if value is not False or int(details[6]) != 1:
                sys.exit(f"STOP: On-chain status at confirmed revocation block {prior_block} "
                         f"is inconsistent for {prior_cert_id}: isValid={value}, status={details[6]}. "
                         "No new transactions sent.")
            print(f"RESUME VERIFIED {prior_cert_id}: revoked at block {prior_block}; isValid=false")

    confirmations = 0

    def tx_send(op, batch_id, cert_id, fn, gas_limit):
        nonlocal confirmations
        if (op, cert_id) in completed:
            print(f"SKIP previously confirmed {op}: {cert_id}")
            return
        nonce = w3.eth.get_transaction_count(signer.address, "pending")
        started = time.perf_counter_ns()
        try:
            estimate = 720_000 if op == "revocation" else fn.estimate_gas({"from": signer.address})
        except Exception as exc:
            sys.exit(f"STOP: {op} gas estimation failed: {type(exc).__name__}: {str(exc)[:160]}")
        gas_limit = max(gas_limit, (estimate * 125 + 99) // 100)
        params = {"from": signer.address, "nonce": nonce, "chainId": CHAIN_ID,
                  "gas": gas_limit, "gasPrice": w3.eth.gas_price}
        unsigned = fn.build_transaction(params)
        signed = signer.sign_transaction(unsigned)
        before_send = time.perf_counter_ns()
        tx_hash = w3.eth.send_raw_transaction(signed.raw_transaction)
        after_send = time.perf_counter_ns()
        # Record broadcast immediately so a timeout cannot silently induce a duplicate send.
        journal = RESULT_DIR / "e2_submissions.jsonl"
        journal.parent.mkdir(exist_ok=True)
        with journal.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"day": args.day, "date_utc": today, "operation": op,
                                "batch_id": batch_id, "certificate_id": cert_id,
                                "nonce": nonce, "tx_hash": tx_hash.hex(), "submitted_at_utc": utc_now()}) + "\n")
            f.flush(); os.fsync(f.fileno())
        try:
            receipt = w3.eth.wait_for_transaction_receipt(tx_hash, timeout=240, poll_latency=1.5)
        except Exception:
            sys.exit(f"STOP: Receipt not confirmed for {tx_hash.hex()}. Resolve this hash before rerunning; no automatic retry.")
        ended = time.perf_counter_ns()
        status = int(receipt.status)
        events = (contract.events.CertificateIssued().process_receipt(receipt)
                  if op == "issuance" else contract.events.CertificateRevoked().process_receipt(receipt))
        row = {"day": args.day, "date_utc": today, "operation": op,
               "batch_id": batch_id, "certificate_id": cert_id, "timestamp_utc": utc_now(),
               "tx_hash": tx_hash.hex(), "nonce": nonce, "block_number": receipt.blockNumber,
               "receipt_status": status, "gas_used": receipt.gasUsed,
               "effective_gas_price_wei": receipt.effectiveGasPrice,
               "build_sign_ms": f"{(before_send-started)/1e6:.3f}",
               "submission_ms": f"{(after_send-before_send)/1e6:.3f}",
               "receipt_wait_ms": f"{(ended-after_send)/1e6:.3f}",
               "send_to_receipt_ms": f"{(ended-before_send)/1e6:.3f}",
               "total_ms": f"{(ended-started)/1e6:.3f}"}
        add_row(tx_path, TX_FIELDS, row)
        if status != 1 or len(events) != 1:
            sys.exit(f"STOP: {op} transaction {tx_hash.hex()} status={status}, matching events={len(events)}")
        completed.add((op, cert_id)); confirmations += 1
        print(f"{op.upper():10} {cert_id}: receipt=1 gas={receipt.gasUsed} "
              f"send-to-receipt={row['send_to_receipt_ms']} ms tx={tx_hash.hex()[:14]}…")

    for index, (batch_id, intensity) in enumerate(chosen, 1):
        if datetime.now(timezone.utc).date().isoformat() != today:
            sys.exit("STOP: UTC date changed during this day slot. Do not mix collection days.")
        cert_id = "E2-" + batch_id
        cid = cid_for_batch(batch_id, intensity)
        # Only E1-eligible samples are used, freshly validated.
        if not gate.evaluate(batch_id)["eligible"]:
            sys.exit(f"STOP: E1 gate rejected {batch_id}.")
        if ("issuance", cert_id) not in completed:
            tx_send("issuance", batch_id, cert_id,
                    contract.functions.issueCertificate(cert_id, signer.address, cid, intensity), 600_000)
        if ("getCertificate", cert_id) not in {(r["operation"], r["certificate_id"])
                  for r in existing_rows(RESULT_DIR / "e2_reads.csv")}:
            result = timed_read(args.day, batch_id, cert_id, "getCertificate",
                                lambda: contract.functions.getCertificate(cert_id).call(
                                    block_identifier=confirmed_receipt_block("issuance", cert_id)))
            if result[0] != cert_id or result[1].lower() != signer.address.lower():
                sys.exit(f"STOP: Unexpected certificate data for {cert_id}")
        if ("isValid_issued", cert_id) not in {(r["operation"], r["certificate_id"])
                  for r in existing_rows(RESULT_DIR / "e2_reads.csv")}:
            if timed_read(args.day, batch_id, cert_id, "isValid_issued",
                          lambda: contract.functions.isValid(cert_id).call(
                              block_identifier=confirmed_receipt_block("issuance", cert_id))) is not True:
                sys.exit(f"STOP: Issued certificate not valid: {cert_id}")
        if ("revocation", cert_id) not in completed:
            tx_send("revocation", batch_id, cert_id,
                    contract.functions.revokeCertificate(cert_id, REASON), 500_000)
    print(f"COMPLETE day={args.day}, new successful transactions={confirmations}")
    print(f"Saved: {tx_path}, {RESULT_DIR / 'e2_reads.csv'}")


if __name__ == "__main__":
    main()
