import time
import uuid
import json
from pathlib import Path

import pandas as pd
import requests


BASE_URL = "http://127.0.0.1:8000"

# These are your default backend tokens from main.py
ADMIN_TOKEN = "admin-token-dev"
PRODUCER_TOKEN = "producer-token-dev"
AUDITOR_TOKEN = "auditor-token-dev"

HEADERS_ADMIN = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
HEADERS_PRODUCER = {"Authorization": f"Bearer {PRODUCER_TOKEN}"}
HEADERS_AUDITOR = {"Authorization": f"Bearer {AUDITOR_TOKEN}"}

# Use your real producer/account address here.
# It must be a valid Ethereum address, otherwise your backend will reject it.
PRODUCER_ADDRESS = "0x7623884bE7F1677b57C0441b74842c819E1bA623"

# Use 10 for thesis prototype testing.
# For stronger results, use 20 or 30 for read-only endpoints.
N_READ_RUNS = 10
N_WRITE_RUNS = 5

RAW_RESULTS_FILE = "api_response_time_raw_results.csv"
SUMMARY_FILE = "api_response_time_summary.csv"


def measure_request(endpoint_name, method, url, **kwargs):
    """
    Measures one HTTP request from request start until full response is received.
    """
    start = time.perf_counter()

    try:
        response = requests.request(method, url, timeout=240, **kwargs)
        end = time.perf_counter()

        elapsed_ms = (end - start) * 1000

        try:
            response_body = response.json()
        except Exception:
            response_body = response.text[:500]

        return {
            "endpoint": endpoint_name,
            "method": method,
            "status_code": response.status_code,
            "success": 200 <= response.status_code < 300,
            "response_time_ms": round(elapsed_ms, 2),
            "response_time_seconds": round(elapsed_ms / 1000, 3),
            "response_body_short": str(response_body)[:500],
        }

    except Exception as e:
        end = time.perf_counter()
        elapsed_ms = (end - start) * 1000

        return {
            "endpoint": endpoint_name,
            "method": method,
            "status_code": "ERROR",
            "success": False,
            "response_time_ms": round(elapsed_ms, 2),
            "response_time_seconds": round(elapsed_ms / 1000, 3),
            "response_body_short": str(e)[:500],
        }


def summarize_results(results):
    df = pd.DataFrame(results)

    summary = (
        df.groupby(["endpoint", "method"])
        .agg(
            number_of_runs=("response_time_ms", "count"),
            successful_runs=("success", "sum"),
            average_response_time_ms=("response_time_ms", "mean"),
            minimum_time_ms=("response_time_ms", "min"),
            maximum_time_ms=("response_time_ms", "max"),
            standard_deviation_ms=("response_time_ms", "std"),
        )
        .reset_index()
    )

    summary["success_rate_percent"] = (
        summary["successful_runs"] / summary["number_of_runs"] * 100
    ).round(2)

    for col in [
        "average_response_time_ms",
        "minimum_time_ms",
        "maximum_time_ms",
        "standard_deviation_ms",
    ]:
        summary[col] = summary[col].round(2)

    return df, summary


def create_test_file(run_id):
    """
    Creates a small synthetic hydrogen production JSON file for IPFS upload.
    """
    test_data = {
        "batch_id": f"BATCH-EVAL-{run_id}",
        "producer": "Synthetic Hydrogen Producer",
        "renewable_energy_source": "wind",
        "electrolyzer_capacity_mw": 25,
        "energy_input_mwh": 40,
        "hydrogen_output_kg": 750,
        "carbon_intensity": 1200,
        "production_location": "Duisburg, Germany",
        "production_date": "2026-03-14",
        "audit_status": "verified",
    }

    file_path = Path(f"batch_eval_{run_id}.json")
    file_path.write_text(json.dumps(test_data, indent=2), encoding="utf-8")
    return file_path


def upload_to_ipfs(run_id):
    """
    Calls your /upload_to_ipfs/ endpoint.
    Your backend expects multipart form-data with file field name: file.
    """
    file_path = create_test_file(run_id)

    with open(file_path, "rb") as f:
        files = {
            "file": (file_path.name, f, "application/json")
        }

        result = measure_request(
            "/upload_to_ipfs/",
            "POST",
            f"{BASE_URL}/upload_to_ipfs/",
            files=files,
        )

    # Extract IPFS hash if successful
    ipfs_hash = None
    if result["success"]:
        try:
            body = requests.Response()
        except Exception:
            pass

    # Because measure_request stores only short text, call once directly here to get actual CID.
    # This direct call is part of the workflow, so we measure issue tests separately.
    with open(file_path, "rb") as f:
        files = {
            "file": (file_path.name, f, "application/json")
        }
        response = requests.post(f"{BASE_URL}/upload_to_ipfs/", files=files, timeout=120)

    if response.status_code == 200:
        ipfs_hash = response.json().get("ipfs_hash")

    return result, ipfs_hash


def issue_certificate(certificate_id, ipfs_hash, wait_for_receipt):
    """
    Calls your /issue_certificate/ endpoint.
    Your backend expects query parameters, not JSON body.
    """
    params = {
        "certificateId": certificate_id,
        "producer": PRODUCER_ADDRESS,
        "ipfsHash": ipfs_hash,
        "carbonIntensity": 1200,
        "wait_for_receipt": str(wait_for_receipt).lower(),
        "receipt_timeout": 180,
    }

    return measure_request(
        "/issue_certificate/ wait_for_receipt=" + str(wait_for_receipt),
        "POST",
        f"{BASE_URL}/issue_certificate/",
        params=params,
        headers=HEADERS_PRODUCER,
    )


def get_certificate_pretty(certificate_id):
    """
    Calls your /get_certificate_pretty/ endpoint.
    Your backend expects certificateId as query parameter.
    """
    return measure_request(
        "/get_certificate_pretty/",
        "GET",
        f"{BASE_URL}/get_certificate_pretty/",
        params={"certificateId": certificate_id},
    )


def verify_certificate(certificate_id):
    """
    Calls your public verification endpoint.
    No auth header required.
    """
    return measure_request(
        "/verify/{certificateId}",
        "GET",
        f"{BASE_URL}/verify/{certificate_id}",
    )


def revoke_certificate(certificate_id, wait_for_receipt):
    """
    Calls your /revoke_certificate/ endpoint.
    Your backend expects JSON body with certificateId and reason.
    """
    payload = {
        "certificateId": certificate_id,
        "reason": "Evaluation test revocation"
    }

    params = {
        "wait_for_receipt": str(wait_for_receipt).lower(),
        "receipt_timeout": 180,
    }

    return measure_request(
        "/revoke_certificate/ wait_for_receipt=" + str(wait_for_receipt),
        "POST",
        f"{BASE_URL}/revoke_certificate/",
        params=params,
        json=payload,
        headers=HEADERS_AUDITOR,
    )


def list_certificates():
    """
    Calls your /certificates endpoint.
    Requires ADMIN or AUDITOR.
    """
    return measure_request(
        "/certificates",
        "GET",
        f"{BASE_URL}/certificates",
        params={"limit": 50, "offset": 0},
        headers=HEADERS_ADMIN,
    )


def audit_events():
    """
    Calls your /audit_events/ endpoint.
    Requires ADMIN or AUDITOR.
    """
    return measure_request(
        "/audit_events/",
        "GET",
        f"{BASE_URL}/audit_events/",
        params={"limit": 200},
        headers=HEADERS_ADMIN,
    )


def main():
    results = []
    issued_certificate_ids = []

    print("Checking backend connection...")
    health = measure_request("/", "GET", f"{BASE_URL}/")
    print(health)
    results.append(health)

    print("\nTesting IPFS upload...")
    uploaded_hashes = []

    for i in range(N_READ_RUNS):
        run_id = f"{i+1:03d}-{uuid.uuid4().hex[:8]}"
        upload_result, ipfs_hash = upload_to_ipfs(run_id)
        results.append(upload_result)

        if ipfs_hash:
            uploaded_hashes.append(ipfs_hash)

        print(f"IPFS upload {i+1}/{N_READ_RUNS}: {upload_result['response_time_ms']} ms")

    if not uploaded_hashes:
        print("\nNo IPFS hash was generated. Check if IPFS daemon is running.")
        raw_df, summary_df = summarize_results(results)
        raw_df.to_csv(RAW_RESULTS_FILE, index=False)
        summary_df.to_csv(SUMMARY_FILE, index=False)
        print(summary_df.to_string(index=False))
        return

    print("\nTesting certificate issuance WITHOUT receipt wait...")
    for i in range(N_WRITE_RUNS):
        certificate_id = f"CERT-EVAL-NOWAIT-{uuid.uuid4().hex[:10]}"
        ipfs_hash = uploaded_hashes[i % len(uploaded_hashes)]

        result = issue_certificate(
            certificate_id=certificate_id,
            ipfs_hash=ipfs_hash,
            wait_for_receipt=False,
        )

        results.append(result)

        if result["success"]:
            issued_certificate_ids.append(certificate_id)

        print(f"Issue no-wait {i+1}/{N_WRITE_RUNS}: {result['response_time_seconds']} s")

    print("\nTesting certificate issuance WITH receipt wait...")
    for i in range(N_WRITE_RUNS):
        certificate_id = f"CERT-EVAL-WAIT-{uuid.uuid4().hex[:10]}"
        ipfs_hash = uploaded_hashes[i % len(uploaded_hashes)]

        result = issue_certificate(
            certificate_id=certificate_id,
            ipfs_hash=ipfs_hash,
            wait_for_receipt=True,
        )

        results.append(result)

        if result["success"]:
            issued_certificate_ids.append(certificate_id)

        print(f"Issue wait {i+1}/{N_WRITE_RUNS}: {result['response_time_seconds']} s")

    if not issued_certificate_ids:
        print("\nNo certificates were issued successfully. Check producer address, certifier role, Sepolia funds, and token.")
    else:
        test_certificate_id = issued_certificate_ids[0]

        print("\nTesting read-only certificate retrieval...")
        for i in range(N_READ_RUNS):
            result = get_certificate_pretty(test_certificate_id)
            results.append(result)
            print(f"Get pretty {i+1}/{N_READ_RUNS}: {result['response_time_ms']} ms")

        print("\nTesting public verification...")
        for i in range(N_READ_RUNS):
            result = verify_certificate(test_certificate_id)
            results.append(result)
            print(f"Verify {i+1}/{N_READ_RUNS}: {result['response_time_ms']} ms")

        print("\nTesting certificate list/search...")
        for i in range(N_READ_RUNS):
            result = list_certificates()
            results.append(result)
            print(f"List certificates {i+1}/{N_READ_RUNS}: {result['response_time_ms']} ms")

        print("\nTesting audit events...")
        for i in range(N_READ_RUNS):
            result = audit_events()
            results.append(result)
            print(f"Audit events {i+1}/{N_READ_RUNS}: {result['response_time_ms']} ms")

        print("\nTesting certificate revocation WITHOUT receipt wait...")
        for i in range(min(N_WRITE_RUNS, len(issued_certificate_ids))):
            result = revoke_certificate(
                certificate_id=issued_certificate_ids[i],
                wait_for_receipt=False,
            )
            results.append(result)
            print(f"Revoke no-wait {i+1}: {result['response_time_seconds']} s")

        print("\nTesting certificate revocation WITH receipt wait...")
        # Use only certificates that are not already revoked.
        remaining_ids = issued_certificate_ids[N_WRITE_RUNS:N_WRITE_RUNS + N_WRITE_RUNS]

        for i, certificate_id in enumerate(remaining_ids):
            result = revoke_certificate(
                certificate_id=certificate_id,
                wait_for_receipt=True,
            )
            results.append(result)
            print(f"Revoke wait {i+1}: {result['response_time_seconds']} s")

    raw_df, summary_df = summarize_results(results)

    raw_df.to_csv(RAW_RESULTS_FILE, index=False)
    summary_df.to_csv(SUMMARY_FILE, index=False)

    print("\nRaw results saved to:", RAW_RESULTS_FILE)
    print("Summary saved to:", SUMMARY_FILE)
    print("\nSummary:")
    print(summary_df.to_string(index=False))


if __name__ == "__main__":
    main()
