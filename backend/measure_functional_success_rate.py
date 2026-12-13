import json
import uuid
from pathlib import Path

import pandas as pd
import requests


BASE_URL = BASE_URL = "http://localhost:8000"

ADMIN_TOKEN = "admin-token-dev"
PRODUCER_TOKEN = "producer-token-dev"
AUDITOR_TOKEN = "auditor-token-dev"

HEADERS_ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
HEADERS_PRODUCER = {"Authorization": f"Bearer {PRODUCER_TOKEN}"}
HEADERS_AUDITOR = {"Authorization": f"Bearer {AUDITOR_TOKEN}"}
HEADERS_INVALID = {"Authorization": "Bearer wrong-token"}

# Replace this with your public Ethereum address, usually ACCOUNT_ADDRESS from .env
PRODUCER_ADDRESS = "0x7623884bE7F1677b57C0441b74842c819E1bA623 "

N_UPLOAD_RUNS = 10
N_ISSUE_RUNS = 5
N_READ_RUNS = 10
N_REVOKE_RUNS = 5
N_NEGATIVE_RUNS = 5


def create_test_file(run_id):
    test_data = {
        "batch_id": f"BATCH-FUNC-{run_id}",
        "producer": "Synthetic Hydrogen Producer",
        "renewable_energy_source": "wind",
        "electrolyzer_capacity_mw": 25,
        "energy_input_mwh": 40,
        "hydrogen_output_kg": 750,
        "carbon_intensity": 1200,
        "production_location": "Duisburg, Germany",
        "production_date": "2026-03-14",
        "audit_status": "verified"
    }

    file_path = Path(f"functional_batch_{run_id}.json")
    file_path.write_text(json.dumps(test_data, indent=2), encoding="utf-8")
    return file_path


def upload_file_to_ipfs(run_id):
    file_path = create_test_file(run_id)

    with open(file_path, "rb") as f:
        files = {"file": (file_path.name, f, "application/json")}
        response = requests.post(
            f"{BASE_URL}/upload_to_ipfs/",
            files=files,
            timeout=120
        )

    success = False
    ipfs_hash = None

    try:
        body = response.json()
        ipfs_hash = body.get("ipfs_hash")
        success = response.status_code == 200 and bool(ipfs_hash)
    except Exception:
        body = response.text

    return success, ipfs_hash, response.status_code, body


def issue_certificate(certificate_id, ipfs_hash):
    params = {
        "certificateId": certificate_id,
        "producer": PRODUCER_ADDRESS,
        "ipfsHash": ipfs_hash,
        "carbonIntensity": 1200,
        "wait_for_receipt": "true",
        "receipt_timeout": 180
    }

    response = requests.post(
        f"{BASE_URL}/issue_certificate/",
        params=params,
        headers=HEADERS_PRODUCER,
        timeout=240
    )

    try:
        body = response.json()
        success = (
            response.status_code == 200
            and body.get("success") is True
            and bool(body.get("transaction_hash"))
        )
    except Exception:
        body = response.text
        success = False

    return success, response.status_code, body


def retrieve_certificate(certificate_id):
    response = requests.get(
        f"{BASE_URL}/get_certificate_pretty/",
        params={"certificateId": certificate_id},
        timeout=120
    )

    try:
        body = response.json()
        cert = body.get("certificate", {})
        success = (
            response.status_code == 200
            and body.get("success") is True
            and cert.get("certificateId") == certificate_id
        )
    except Exception:
        body = response.text
        success = False

    return success, response.status_code, body


def verify_certificate(certificate_id):
    response = requests.get(
        f"{BASE_URL}/verify/{certificate_id}",
        timeout=120
    )

    try:
        body = response.json()
        success = (
            response.status_code == 200
            and body.get("success") is True
            and "valid" in body
        )
    except Exception:
        body = response.text
        success = False

    return success, response.status_code, body


def revoke_certificate(certificate_id):
    payload = {
        "certificateId": certificate_id,
        "reason": "Functional evaluation test revocation"
    }

    params = {
        "wait_for_receipt": "true",
        "receipt_timeout": 180
    }

    response = requests.post(
        f"{BASE_URL}/revoke_certificate/",
        params=params,
        json=payload,
        headers=HEADERS_AUDITOR,
        timeout=240
    )

    try:
        body = response.json()
        success = (
            response.status_code == 200
            and body.get("success") is True
            and bool(body.get("tx_hash"))
        )
    except Exception:
        body = response.text
        success = False

    return success, response.status_code, body


def retrieve_audit_events():
    response = requests.get(
        f"{BASE_URL}/audit_events/",
        params={"limit": 200},
        headers=HEADERS_ADMIN,
        timeout=120
    )

    try:
        body = response.json()
        success = (
            response.status_code == 200
            and body.get("success") is True
            and "events" in body
        )
    except Exception:
        body = response.text
        success = False

    return success, response.status_code, body


def invalid_certificate_query():
    fake_id = f"INVALID-{uuid.uuid4().hex[:10]}"

    response = requests.get(
        f"{BASE_URL}/get_certificate_pretty/",
        params={"certificateId": fake_id},
        timeout=120
    )

    try:
        body = response.json()

        # This is successful if the system correctly reports not found.
        success = (
            response.status_code == 200
            and body.get("success") is False
        )
    except Exception:
        body = response.text
        success = False

    return success, response.status_code, body


def unauthorized_revoke_attempt(certificate_id):
    payload = {
        "certificateId": certificate_id,
        "reason": "Unauthorized revocation attempt"
    }

    response = requests.post(
        f"{BASE_URL}/revoke_certificate/",
        json=payload,
        headers=HEADERS_INVALID,
        timeout=120
    )

    try:
        body = response.json()
    except Exception:
        body = response.text

    # This is successful if the backend correctly rejects the request.
    success = response.status_code in [401, 403]

    return success, response.status_code, body


def add_result(results, test_case, success, status_code, details=""):
    results.append({
        "test_case": test_case,
        "success": success,
        "status_code": status_code,
        "details": str(details)[:300]
    })


def summarize(results):
    df = pd.DataFrame(results)

    summary = (
        df.groupby("test_case")
        .agg(
            number_of_test_runs=("success", "count"),
            successful_runs=("success", "sum")
        )
        .reset_index()
    )

    summary["failed_runs"] = (
        summary["number_of_test_runs"] - summary["successful_runs"]
    )

    summary["success_rate_percent"] = (
        summary["successful_runs"] / summary["number_of_test_runs"] * 100
    ).round(2)

    return df, summary


def main():
    results = []
    ipfs_hashes = []
    issued_certificate_ids = []

    print("Checking backend connection...")
    try:
        health = requests.get(f"{BASE_URL}/", timeout=30)
        if health.status_code != 200:
            print("Backend is not responding correctly.")
            return
        print("Backend is running.")
    except Exception as e:
        print("Backend is not reachable:", e)
        return

    print("\nTesting IPFS upload and CID generation...")
    for i in range(N_UPLOAD_RUNS):
        run_id = f"{i+1:03d}-{uuid.uuid4().hex[:8]}"
        success, ipfs_hash, status_code, body = upload_file_to_ipfs(run_id)

        add_result(results, "Upload production document to IPFS", success, status_code, body)
        add_result(results, "Generate IPFS CID", bool(ipfs_hash), status_code, body)

        if ipfs_hash:
            ipfs_hashes.append(ipfs_hash)

        print(f"IPFS upload {i+1}/{N_UPLOAD_RUNS}: {'PASSED' if success else 'FAILED'}")

    if not ipfs_hashes:
        print("\nNo IPFS hashes generated. Stop test.")
        raw_df, summary_df = summarize(results)
        raw_df.to_csv("functional_test_raw_results.csv", index=False)
        summary_df.to_csv("functional_test_success_rate_summary.csv", index=False)
        print(summary_df)
        return

    print("\nTesting certificate issuance...")
    for i in range(N_ISSUE_RUNS):
        certificate_id = f"CERT-FUNC-{uuid.uuid4().hex[:10]}"
        ipfs_hash = ipfs_hashes[i % len(ipfs_hashes)]

        success, status_code, body = issue_certificate(certificate_id, ipfs_hash)
        add_result(results, "Issue blockchain certificate", success, status_code, body)

        if success:
            issued_certificate_ids.append(certificate_id)

        print(f"Issue certificate {i+1}/{N_ISSUE_RUNS}: {'PASSED' if success else 'FAILED'}")

    if issued_certificate_ids:
        test_certificate_id = issued_certificate_ids[0]

        print("\nTesting certificate retrieval...")
        for i in range(N_READ_RUNS):
            success, status_code, body = retrieve_certificate(test_certificate_id)
            add_result(results, "Retrieve certificate metadata", success, status_code, body)
            print(f"Retrieve certificate {i+1}/{N_READ_RUNS}: {'PASSED' if success else 'FAILED'}")

        print("\nTesting public certificate verification...")
        for i in range(N_READ_RUNS):
            success, status_code, body = verify_certificate(test_certificate_id)
            add_result(results, "Public certificate verification", success, status_code, body)
            print(f"Verify certificate {i+1}/{N_READ_RUNS}: {'PASSED' if success else 'FAILED'}")

        print("\nTesting certificate revocation...")
        revoke_candidates = issued_certificate_ids[:N_REVOKE_RUNS]

        for i, certificate_id in enumerate(revoke_candidates):
            success, status_code, body = revoke_certificate(certificate_id)
            add_result(results, "Revoke active certificate", success, status_code, body)
            print(f"Revoke certificate {i+1}/{len(revoke_candidates)}: {'PASSED' if success else 'FAILED'}")

        print("\nTesting unauthorized revocation rejection...")
        for i in range(N_NEGATIVE_RUNS):
            success, status_code, body = unauthorized_revoke_attempt(test_certificate_id)
            add_result(results, "Reject unauthorized revocation request", success, status_code, body)
            print(f"Unauthorized revoke {i+1}/{N_NEGATIVE_RUNS}: {'PASSED' if success else 'FAILED'}")

    print("\nTesting invalid certificate query rejection...")
    for i in range(N_NEGATIVE_RUNS):
        success, status_code, body = invalid_certificate_query()
        add_result(results, "Reject invalid certificate query", success, status_code, body)
        print(f"Invalid query {i+1}/{N_NEGATIVE_RUNS}: {'PASSED' if success else 'FAILED'}")

    print("\nTesting audit event retrieval...")
    for i in range(N_READ_RUNS):
        success, status_code, body = retrieve_audit_events()
        add_result(results, "Retrieve blockchain audit events", success, status_code, body)
        print(f"Audit events {i+1}/{N_READ_RUNS}: {'PASSED' if success else 'FAILED'}")

    raw_df, summary_df = summarize(results)

    raw_df.to_csv("functional_test_raw_results.csv", index=False)
    summary_df.to_csv("functional_test_success_rate_summary.csv", index=False)

    print("\nRaw results saved to: functional_test_raw_results.csv")
    print("Summary saved to: functional_test_success_rate_summary.csv")
    print("\nFunctional Test Success Rate Summary:")
    print(summary_df.to_string(index=False))


if __name__ == "__main__":
    main()

