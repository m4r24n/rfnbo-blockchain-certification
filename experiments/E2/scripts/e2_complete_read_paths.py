#!/usr/bin/env python3
"""E2 missing HTTP/read and IPFS timing paths (no Ethereum transactions).

Run from the existing h2-traceability-e1/backend working directory with its .venv.
Measures 30 successful requests per supervisor-required path:
  API certificate retrieval, public verification, E1 rule rejection, IPFS upload.
Writes only a local CSV and 30 tiny synthetic files to the configured IPFS Kubo.
NO issuance, NO revocation and NO Ethereum RPC transaction writes.

Times are client-observed HTTP request/response durations, not internal FastAPI
stage timings. Do not mix with direct eth_call timings or send-to-receipt E2.
"""
from __future__ import annotations

import csv
import hashlib
import json
import os
import platform
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    import requests
except ImportError:
    raise SystemExit("The backend venv must contain requests: source .venv/bin/activate")

ROOT = Path.cwd().resolve()
BASE_URL = os.environ.get("E2_API_URL", "http://127.0.0.1:8000").rstrip("/")
RESULT_DIR = ROOT / "e2_results"
OUT = RESULT_DIR / "e2_missing_api_ipfs.csv"
TX_CSV = RESULT_DIR / "e2_transactions.csv"
FIELDS = ["operation", "trial", "reference_id", "timestamp_utc", "http_status",
          "success", "elapsed_ms", "response_bytes", "payload_bytes",
          "payload_sha256", "cid", "note"]
SAMPLE_COUNT = 30
TIMEOUT = (4, 75)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_row(values):
    RESULT_DIR.mkdir(parents=True, exist_ok=True)
    fresh = not OUT.exists() or OUT.stat().st_size == 0
    with OUT.open("a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDS)
        if fresh:
            writer.writeheader()
        writer.writerow({k: values.get(k, "") for k in FIELDS})


def completed():
    if not OUT.exists():
        return set()
    with OUT.open(encoding="utf-8", newline="") as f:
        data = list(csv.DictReader(f))
    return {(r["operation"], int(r["trial"])) for r in data if r.get("success") == "1"}


def local_token():
    # Deliberately read only the token variable; never print .env/private keys.
    for key in ("ADMIN_TOKEN",):
        from_env = os.environ.get(key)
        if from_env:
            return from_env
    cfg = ROOT / ".env"
    if cfg.exists():
        lines = cfg.read_text(encoding="utf-8").splitlines()
        for key in ("ADMIN_TOKEN",):
            for line in lines:
                match = re.match(r"^\s*" + re.escape(key) + r"\s*=\s*(.*?)\s*$", line)
                if match:
                    val = match.group(1).split(" #", 1)[0].strip().strip('"\'')
                    if val:
                        return val
    # The unmodified research backend has this default when no tokens configured.
    return "admin-token-dev"


def ensure_safe_rejection_code():
    # Do NOT post to /certify unless the installed E1 code shows a return BEFORE
    # any eth_sendRawTransaction call. Fail closed if its layout changed.
    main = ROOT / "main.py"
    if not main.exists():
        raise RuntimeError(f"Backend main.py not found: {main}")
    source = main.read_text(encoding="utf-8")
    start = source.find("async def certify_batch(")
    end = source.find("\n@app.", start + 1)
    if start < 0:
        raise RuntimeError("Cannot locate certify_batch; refusing POST requests")
    body = source[start:end if end > start else len(source)]
    stop_guard = re.search(r"if\s+not\s+decision\[['\"]eligible['\"]\]:\s*return\s*\{", body)
    missing_submit = "'submitted': False" in body
    send = body.find("send_raw_transaction")
    if not stop_guard or not missing_submit or send < 0 or stop_guard.start() > send:
        raise RuntimeError("Expected E1 early-return guard not found; refusing all /certify POSTs")


def certificates():
    if not TX_CSV.is_file():
        raise RuntimeError(f"Required E2 transaction file missing: {TX_CSV}")
    with TX_CSV.open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    ids = sorted({r["certificate_id"] for r in rows
                  if r["operation"] == "issuance" and r["receipt_status"] == "1"})
    revoked = {r["certificate_id"] for r in rows
               if r["operation"] == "revocation" and r["receipt_status"] == "1"}
    ids = [cid for cid in ids if cid in revoked]
    if len(ids) < SAMPLE_COUNT:
        raise RuntimeError(f"Need 30 issuance+revocation receipt pairs; found {len(ids)}")
    return ids[:SAMPLE_COUNT]


def rejected_batches():
    sys.path.insert(0, str(ROOT))
    from e1_runtime import gate
    ids = [b["batch_id"] for b in gate.list_batches()
           if gate.evaluate(b["batch_id"])["eligible"] is False]
    if len(ids) < SAMPLE_COUNT:
        raise RuntimeError(f"Need 30 E1 rejected batches; found {len(ids)}")
    return ids[:SAMPLE_COUNT]


def fixture(i):
    # Unique, fixed-size, synthetic 4 KiB JSON evidence per trial.
    item = {"experiment": "E2 IPFS upload latency only", "trial": i,
            "provenance": "synthetic benchmark fixture, not a hydrogen certificate"}
    core = json.dumps(item, sort_keys=True, separators=(",", ":")).encode()
    if len(core) > 4096:
        raise ValueError("Fixture unexpectedly longer than 4 KiB")
    return core + (b" " * (4096 - len(core)))


def measure_request(session, op, trial, ref, method, url, *, json_data=None,
                    files=None, check=None, payload=None):
    when = utc_now()
    tick = time.perf_counter_ns()
    try:
        response = session.request(method, url, json=json_data, files=files, timeout=TIMEOUT)
        duration_ms = (time.perf_counter_ns() - tick) / 1e6
        try:
            obj = response.json()
        except ValueError:
            obj = None
        ok, note = check(response, obj) if check else (response.ok, "")
        cid = obj.get("ipfs_hash", "") if isinstance(obj, dict) else ""
        add_row({"operation": op, "trial": trial, "reference_id": ref,
                 "timestamp_utc": when, "http_status": response.status_code,
                 "success": "1" if ok else "0", "elapsed_ms": f"{duration_ms:.6f}",
                 "response_bytes": len(response.content),
                 "payload_bytes": len(payload) if payload is not None else "",
                 "payload_sha256": hashlib.sha256(payload).hexdigest() if payload is not None else "",
                 "cid": cid, "note": note[:250]})
        if not ok:
            raise RuntimeError(f"{op} trial {trial}: HTTP {response.status_code}; {note[:250]}")
        return cid
    except requests.RequestException as exc:
        duration_ms = (time.perf_counter_ns() - tick) / 1e6
        add_row({"operation": op, "trial": trial, "reference_id": ref,
                 "timestamp_utc": when, "http_status": "", "success": "0",
                 "elapsed_ms": f"{duration_ms:.6f}", "note": type(exc).__name__})
        raise RuntimeError(f"{op} trial {trial}: HTTP connection failed ({type(exc).__name__})") from exc


def check_retrieval(response, obj):
    if not response.ok or not isinstance(obj, dict) or obj.get("success") is not True:
        return False, "certificate retrieval did not succeed"
    if obj.get("certificate", {}).get("statusText") != "REVOKED":
        return False, "expected revoked certificate"
    return True, "revoked certificate retrieved"


def check_verify(response, obj):
    if not response.ok or not isinstance(obj, dict) or obj.get("success") is not True:
        return False, "public verification did not succeed"
    if obj.get("valid") is not False:
        return False, "revoked certificate unexpectedly valid"
    return True, "revocation correctly reported invalid"


def check_reject(response, obj):
    if not response.ok or not isinstance(obj, dict):
        return False, "rule-gate request failed"
    if obj.get("eligible") is not False or obj.get("submitted") is not False:
        return False, "STOP: response does not demonstrate pre-submission rejection"
    if obj.get("confirmed") is not False:
        return False, "unexpected confirmed blockchain operation"
    return True, "E1 rejected; no blockchain submission"


def check_ipfs(response, obj):
    if not response.ok or not isinstance(obj, dict) or not obj.get("ipfs_hash"):
        return False, "IPFS upload unavailable or CID missing"
    return True, "4 KiB synthetic file stored by local Kubo"


def main():
    if not (ROOT / "main.py").is_file() or not (ROOT / "e1_runtime" / "gate.py").is_file():
        raise SystemExit("Run from the h2-traceability-e1/backend directory (containing main.py and e1_runtime).")
    print("E2 remaining API/IPFS read paths | 30 successful calls per operation")
    print("No Ethereum transactions. Client-observed HTTP times, not internal server-stage timings.")
    print(f"API: {BASE_URL} | results: {OUT}")
    cert_ids = certificates()
    rejected = rejected_batches()
    ensure_safe_rejection_code()
    done = completed()
    session = requests.Session()
    session.trust_env = False   # Force localhost directly, bypass system HTTP proxies.
    session.headers.update({"User-Agent": "E2-read-paths-research/1.0"})
    session.headers["Authorization"] = "Bearer " + local_token()
    try:
        resp = session.get(BASE_URL + "/", timeout=(4, 10))
        resp.raise_for_status()
    except requests.RequestException as exc:
        raise SystemExit(f"FastAPI is not reachable at {BASE_URL}; start uvicorn first. ({type(exc).__name__})")

    plans = [
        ("api_certificate_retrieval", cert_ids, "GET", check_retrieval),
        ("api_public_verification", cert_ids, "GET", check_verify),
        ("api_rule_rejection", rejected, "POST", check_reject),
        ("api_ipfs_upload_4k", list(range(1, SAMPLE_COUNT + 1)), "POST", check_ipfs),
    ]
    for op, items, method, checker in plans:
        already = sum((op, i) in done for i in range(1, SAMPLE_COUNT + 1))
        print(f"{op}: {already}/{SAMPLE_COUNT} already successful")
        for i, record in enumerate(items, start=1):
            if (op, i) in done:
                continue
            if op == "api_certificate_retrieval":
                url = BASE_URL + "/get_certificate_pretty/"
                # Query parameters are untrusted; requests.Session encodes them safely.
                url += "?" + requests.compat.urlencode({"certificateId": record})
                kwargs = {}
                ref = record
            elif op == "api_public_verification":
                url = BASE_URL + "/verify/" + requests.utils.quote(record, safe="")
                kwargs = {}
                ref = record
            elif op == "api_rule_rejection":
                url = BASE_URL + "/batches/" + requests.utils.quote(record, safe="") + "/certify"
                kwargs = {"json_data": {"ipfsHash": "synthetic-no-ipfs-write",
                                        "producerAddress": "0x1111111111111111111111111111111111111111"}}
                ref = record
            else:
                url = BASE_URL + "/upload_to_ipfs/"
                blob = fixture(i)
                kwargs = {"files": {"file": (f"e2_fixture_{i:02}.json", blob, "application/json")},
                          "payload": blob}
                ref = f"synthetic-4k-{i:02}"
            measure_request(session, op, i, ref, method, url, check=checker, **kwargs)
            done.add((op, i))
            if i % 10 == 0 or i == SAMPLE_COUNT:
                print(f"  {op}: {i}/{SAMPLE_COUNT} successful")
        print(f"COMPLETE {op}: {SAMPLE_COUNT}/{SAMPLE_COUNT}")
    print("COMPLETE: 30 successful calls for each of the 4 required E2 HTTP paths.")
    print("Saved:", OUT)
    print("Separate direct RPC write/read statistics already collected; do not combine timing definitions.")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, ValueError) as exc:
        print("STOP:", exc)
        print("Recorded successful observations are preserved; rerun the same command after resolving the issue.")
        sys.exit(1)
