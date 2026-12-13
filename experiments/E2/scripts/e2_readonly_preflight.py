#!/usr/bin/env python3
"""E2 read-only preparation for the hydrogen thesis prototype.

No POST requests to FastAPI, no blockchain transactions, no private-key usage.
Run from the copied h2-traceability-e1/backend directory with its .venv active.
The three-call GET timings are SMOKE TESTS, not final E2 statistics.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import platform
import statistics
import subprocess
import sys
import time
from urllib.parse import urlsplit


def version(package: str) -> str | None:
    try:
        return metadata.version(package)
    except metadata.PackageNotFoundError:
        return None


def file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for buf in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(buf)
    return h.hexdigest()


def machine_info() -> dict:
    info = {
        'os': platform.platform(),
        'cpu_architecture': platform.machine(),
        'processor': platform.processor() or 'not reported',
        'cpu_logical_count': os.cpu_count(),
        'python_version': sys.version.split()[0],
        'versions': {p: version(p) for p in ('web3', 'fastapi', 'uvicorn', 'requests', 'python-dotenv', 'pandas', 'cryptography')},
    }
    try:
        import psutil
        info['ram_bytes'] = psutil.virtual_memory().total
    except ImportError:
        info['ram_bytes'] = None
    try:
        p = subprocess.run(['node', '--version'], capture_output=True, text=True, timeout=3, check=True)
        info['node_version'] = p.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        info['node_version'] = None
    return info


def safe_provider_label(url: str | None) -> str:
    if not url:
        return 'not configured'
    try:
        host = (urlsplit(url).hostname or '').lower()
        if 'publicnode.com' in host:
            return 'PublicNode'
        if 'infura.io' in host:
            return 'Infura'
        if 'alchemy.com' in host:
            return 'Alchemy'
        if 'ankr.com' in host:
            return 'Ankr'
        return 'RPC provider (hostname withheld)'
    except ValueError:
        return 'RPC provider (hostname withheld)'


def load_abi(path: Path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if isinstance(data.get('abi'), list):
            return data['abi']
    raise ValueError('Could not find ABI array')


def rpc_checks(backend: Path) -> dict:
    # Read backend .env for configuration, not for display or export.
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=backend / '.env', override=False)
    except ImportError:
        pass
    rpc_url = os.environ.get('RPC_URL')
    addr = os.environ.get('CONTRACT_ADDRESS')
    account = os.environ.get('ACCOUNT_ADDRESS')
    result = {
        'rpc_provider': safe_provider_label(rpc_url),
        'rpc_configured': bool(rpc_url),
        'contract_address': addr or None,
        'account_address': account or None,
        'signing_key_present': bool(os.environ.get('PRIVATE_KEY')),  # NEVER export actual key.
        'chain_id': None,
        'latest_block': None,
        'latest_block_timestamp_utc': None,
        'contract_code_present': None,
        'runtime_code_keccak256': None,
        'account_has_certifier_role': None,
        'contract_owner': None,
        'rpc_check_status': 'not checked',
    }
    if not rpc_url:
        result['rpc_check_status'] = 'RPC_URL missing'
        return result
    try:
        from web3 import Web3
        w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={'timeout': 10}))
        result['chain_id'] = int(w3.eth.chain_id)
        latest = w3.eth.get_block('latest')
        result['latest_block'] = int(latest['number'])
        result['latest_block_timestamp_utc'] = datetime.fromtimestamp(int(latest['timestamp']), tz=timezone.utc).isoformat()
        if addr and Web3.is_address(addr):
            checksum_addr = Web3.to_checksum_address(addr)
            runtime = w3.eth.get_code(checksum_addr)
            result['contract_code_present'] = len(runtime) > 0
            if runtime:
                result['runtime_code_keccak256'] = Web3.keccak(runtime).hex()
            abi_path = backend / 'contract_abi.json'
            if abi_path.exists() and runtime:
                contract = w3.eth.contract(address=checksum_addr, abi=load_abi(abi_path))
                try:
                    result['contract_owner'] = contract.functions.owner().call()
                except (AttributeError, ValueError):
                    pass
                if account and Web3.is_address(account):
                    try:
                        role = contract.functions.CERTIFIER_ROLE().call()
                        result['account_has_certifier_role'] = bool(contract.functions.hasRole(role, Web3.to_checksum_address(account)).call())
                    except (AttributeError, ValueError):
                        pass
        result['rpc_check_status'] = 'ok'
    except Exception as e:
        # Some RPC providers include credentials in exception text; export type only.
        result['rpc_check_status'] = f'error: {type(e).__name__} (details suppressed)'
    return result


def read_trial(api_url: str, repeats: int, out_csv: Path) -> dict:
    try:
        import requests
    except ImportError:
        return {'status': 'requests package missing', 'total_calls': 0}
    # Non-mutating endpoints present in the E1 integration.
    endpoints = {
        'e1_rule_evaluation_read': '/batches/RFNBO-E1-0279/evaluation',
        'batch_retrieval_read': '/batches/RFNBO-E1-0279',
    }
    rows = []
    for kind, route in endpoints.items():
        for run in range(1, repeats + 1):
            started_utc = datetime.now(tz=timezone.utc).isoformat()
            t0 = time.perf_counter_ns()
            status = None
            error_type = None
            eligible = None
            try:
                response = requests.get(api_url.rstrip('/') + route, timeout=10)
                status = response.status_code
                if response.ok and kind == 'e1_rule_evaluation_read':
                    eligible = response.json().get('computed_evaluation', {}).get('eligible')
            except requests.RequestException as exc:
                error_type = type(exc).__name__
            duration_ms = (time.perf_counter_ns() - t0) / 1_000_000
            rows.append({
                'operation': kind, 'trial': run, 'start_utc': started_utc,
                'api_client_round_trip_ms': round(duration_ms, 3),
                'http_status': status, 'expected_rejection_eligible': eligible,
                'error_type': error_type,
            })
    with out_csv.open('w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]) if rows else ['operation', 'trial'])
        writer.writeheader()
        writer.writerows(rows)
    grouped = {}
    for kind in endpoints:
        items = [r for r in rows if r['operation'] == kind]
        ok = [r['api_client_round_trip_ms'] for r in items if r['http_status'] == 200]
        grouped[kind] = {'calls': len(items), 'http_200': len(ok), 'pilot_median_ms': statistics.median(ok) if ok else None}
    return {'status': 'completed', 'total_calls': len(rows), 'operation_summary': grouped,
            'interpretation': 'Preliminary API client round-trip times only. Not E2 production metrics.'}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend-dir', type=Path, default=Path.cwd(), help='Existing backend directory (default: current directory)')
    parser.add_argument('--api-url', default='http://127.0.0.1:8000')
    parser.add_argument('--repeats', type=int, default=3, help='Read-only GET calls per endpoint; 0 disables GET checks')
    args = parser.parse_args()
    if not (0 <= args.repeats <= 100):
        parser.error('--repeats must be between 0 and 100')
    backend = args.backend_dir.expanduser().resolve()
    if not (backend / 'main.py').is_file():
        parser.error(f'No main.py in {backend}; run from h2-traceability-e1/backend')
    output_dir = backend / 'e2_preflight'
    output_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    manifest = {
        'study': 'E2 read-only readiness and instrumentation pilot',
        'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'ready_for_final_e2_write_measurements': False,
        'reason': 'Supervisor requires E7 security fixes and E5 variant freeze before E2 writes.',
        'clock_definitions': {
            'write': 'server monotonic clock, immediately before eth_sendRawTransaction until status=1 receipt returned',
            'api': 'server request entry through full completed response, separately',
            'read_smoke': 'external local HTTP GET round-trip; not server-side component latency',
        },
        'required_after_freeze': {'successful_issuances': 30, 'successful_revocations': 30,
                                  'windows_on_distinct_days': 3,
                                  'per_read_path': 30,
                                  'stages': ['validation', 'IPFS add', 'transaction build and sign', 'send', 'receipt wait', 'SQLite write']},
        'environment': machine_info(),
        'source_hashes_sha256': {str(p.relative_to(backend)): file_sha256(p) for p in
                                 [backend / 'main.py', backend / 'contract_abi.json',
                                  backend / 'e1_runtime' / 'batches_e1.csv',
                                  backend / 'e1_runtime' / 'hourly_operations_e1.csv']},
        'blockchain_read_only': rpc_checks(backend),
        'read_only_http_smoke': {'status': 'skipped'},
    }
    if args.repeats:
        out_csv = output_dir / f'e2_get_pilot_{stamp}.csv'
        manifest['read_only_http_smoke'] = read_trial(args.api_url, args.repeats, out_csv)
        manifest['read_only_http_smoke']['csv_filename'] = out_csv.name
    report = output_dir / f'e2_preflight_{stamp}.json'
    report.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    rpc = manifest['blockchain_read_only']
    print('E2 PREFLIGHT — READ ONLY. No transactions sent.')
    print('Contract:', rpc['contract_address'] or '(not configured)')
    print('RPC:', rpc['rpc_provider'], '| status:', rpc['rpc_check_status'], '| chain:', rpc['chain_id'])
    print('Contract bytecode present:', rpc['contract_code_present'])
    print('Configured account has CERTIFIER_ROLE:', rpc['account_has_certifier_role'])
    reads = manifest['read_only_http_smoke']
    for operation, s in reads.get('operation_summary', {}).items():
        print(f"{operation}: HTTP 200={s['http_200']}/{s['calls']} (pilot median={s['pilot_median_ms']} ms)")
    print('Wrote:', report)
    if args.repeats:
        print('Wrote:', output_dir / reads['csv_filename'])
    print('Not a final E2 performance dataset. E7/E5 freeze must come first.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
