#!/usr/bin/env python3
"""E2 supplemental local stage measurements; DOES NOT write to Ethereum.

Uses the existing backend functions to time 30 E1 eligibility validations,
30 temporary-SQLite certificate index writes, and 30 local-IPFS upload calls.
These are separate local function benchmarks, NOT contemporaneous stages from
previously measured on-chain transactions and NOT end-to-end HTTP timings.

Run from the existing h2-traceability-e1/backend directory:
    source .venv/bin/activate
    python "$HOME/Downloads/e2_minimal_local_stage_profile.py"

Only expected persistent outputs:
    backend/e2_results/e2_local_stage_timings.csv
    local IPFS blocks for 30 new synthetic 4 KiB test files.

No Ethereum transactions, contract deployments, private-key operations, or
changes to the live SQLite database. Any SQLite writes use a temporary DB.
"""

from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import os
import statistics
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from starlette.datastructures import UploadFile

EXPECTED_CONTRACT = "0x90D2F55ce7090211bF589403cFdaD66CC2735F36"
N = 30
CSV_PATH = Path("e2_results/e2_local_stage_timings.csv")
FIELDS = ["operation", "trial", "timestamp_utc", "elapsed_ms", "success", "reference_id", "note", "backend_sha256"]


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load_rows():
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(newline="", encoding="utf-8") as fp:
        return list(csv.DictReader(fp))


def record(row):
    CSV_PATH.parent.mkdir(parents=True, exist_ok=True)
    fresh = not CSV_PATH.exists() or CSV_PATH.stat().st_size == 0
    with CSV_PATH.open("a", newline="", encoding="utf-8") as fp:
        writer = csv.DictWriter(fp, fieldnames=FIELDS)
        if fresh:
            writer.writeheader()
        writer.writerow(row)
        fp.flush()
        os.fsync(fp.fileno())


def completed(operation, sha):
    rows = load_rows()
    hashes = {r["backend_sha256"] for r in rows}
    if hashes and hashes != {sha}:
        sys.exit("STOP: The existing timing CSV belongs to another backend source version. No measurements taken.")
    good = [r for r in rows if r["operation"] == operation and r["success"] == "1"]
    seen = [int(r["trial"]) for r in good]
    if len(seen) != len(set(seen)):
        sys.exit(f"STOP: Duplicate successful trials in {operation}; investigate before continuing.")
    return set(seen)


def measured(operation, trial, ref, fn, check, sha, note):
    start = time.perf_counter_ns()
    outcome = fn()
    elapsed_ms = (time.perf_counter_ns() - start) / 1e6
    if not check(outcome):
        raise RuntimeError(f"Unexpected result in {operation} trial {trial}: {str(outcome)[:100]}")
    record({"operation": operation, "trial": trial,
            "timestamp_utc": utc_now(), "elapsed_ms": f"{elapsed_ms:.6f}",
            "success": "1", "reference_id": ref, "note": note,
            "backend_sha256": sha})


def ipfs_data(trial):
    # Distinct controlled 4 KiB synthetic files; never claim these are real evidence.
    prefix = f"E2 local IPFS stage profile, synthetic file {trial:03d}\n".encode()
    digest = hashlib.sha256(prefix).digest()
    return (prefix + digest * ((4096 // len(digest)) + 2))[:4096]


async def ipfs_trials(main, sha):
    op = "ipfs_endpoint_function_local"
    done = completed(op, sha)
    for i in range(1, N + 1):
        if i in done:
            continue
        payload = ipfs_data(i)
        upload = UploadFile(file=io.BytesIO(payload), filename=f"e2_local_stage_{i:03d}.bin")
        start = time.perf_counter_ns()
        result = await main.upload_to_ipfs(upload)
        elapsed_ms = (time.perf_counter_ns() - start) / 1e6
        cid = result.get("ipfs_hash") if isinstance(result, dict) else None
        if not cid:
            raise RuntimeError(f"IPFS trial {i} did not return a CID")
        record({"operation": op, "trial": i, "timestamp_utc": utc_now(),
                "elapsed_ms": f"{elapsed_ms:.6f}", "success": "1",
                "reference_id": cid, "note": "4 KiB synthetic; local backend upload function; includes Kubo HTTP call",
                "backend_sha256": sha})
    print(f"PASS {op}: {len(completed(op, sha))}/{N}")


def main_run():
    if Path.cwd().name != "backend" or not Path("main.py").is_file():
        sys.exit("STOP: Run this from h2-traceability-e1/backend; no measurements taken.")

    sha = hashlib.sha256(Path("main.py").read_bytes()).hexdigest()
    # Import the actual running backend functions, NOT copied or rewritten logic.
    # Its module connects to RPC during startup, but this script never signs/sends.
    import main

    if main.CONTRACT_ADDRESS.lower() != EXPECTED_CONTRACT.lower():
        sys.exit("STOP: Backend is not configured for the frozen E7 contract.")

    print("E2 local stage profiling | no Ethereum transactions | 30 trials per stage")
    print("Measures independent backend functions, not a single end-to-end issuance.")
    print(f"Source main.py SHA256: {sha}")
    print(f"Results: {CSV_PATH.resolve()}")

    all_batches = main.e1_gate.list_batches()
    eligible = []
    for b in all_batches:
        result = main.e1_gate.evaluate(b["batch_id"])
        if result is not None and result["eligible"]:
            eligible.append(b["batch_id"])
        if len(eligible) >= N:
            break
    if len(eligible) < N:
        sys.exit("STOP: Fewer than 30 eligible E1 research batches.")

    op = "e1_validation_function_local"
    done = completed(op, sha)
    for i, batch_id in enumerate(eligible, 1):
        if i in done:
            continue
        measured(op, i, batch_id,
                 lambda b=batch_id: main.evaluate_batch_compliance({"batch_id": b}),
                 lambda result: result["eligible"] is True,
                 sha, "E1 eligibility computation only; no signing or HTTP")
    print(f"PASS {op}: {len(completed(op, sha))}/{N}")

    # Operate on a temporary SQLite DB; do not touch the live index.
    op = "sqlite_upsert_function_tempdb_local"
    done = completed(op, sha)
    original_db_path = main.DB_PATH
    try:
        with tempfile.TemporaryDirectory(prefix="e2_stage_sqlite_") as tmp:
            main.DB_PATH = str(Path(tmp) / "e2_local.sqlite3")
            main.init_db()
            for i in range(1, N + 1):
                if i in done:
                    continue
                cid = f"E2-STAGE-LOCAL-{i:03d}"
                measured(op, i, cid,
                    lambda cert_id=cid: main.upsert_certificate_row(
                        certificate_id=cert_id,
                        producer=main.ACCOUNT_ADDRESS,
                        certifier=main.ACCOUNT_ADDRESS,
                        ipfs_hash="bafybeie2studyonlynotanactualcid",
                        carbon_intensity=13000,
                        issued_at=main.now_unix(), status=0,
                        revoke_reason="", tx_hash="synthetic-local-no-transaction"),
                    lambda outcome: outcome is None,
                    sha, "Actual SQLite upsert function; temporary DB; excludes DB schema creation")
    finally:
        main.DB_PATH = original_db_path
    print(f"PASS {op}: {len(completed(op, sha))}/{N}")

    try:
        asyncio.run(ipfs_trials(main, sha))
    except Exception as exc:
        sys.exit(f"STOP: IPFS stage unavailable ({type(exc).__name__}: {str(exc)[:160]}). "
                 "Existing successful results are preserved. No Ethereum transactions sent.")

    print("COMPLETE: 30 successful local-function timing samples for validation, SQLite and IPFS.")
    print("Note: these are supplementary stage microbenchmarks, NOT the historical 60-write path.")


if __name__ == "__main__":
    main_run()
