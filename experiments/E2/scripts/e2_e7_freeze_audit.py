#!/usr/bin/env python3
"""Read-only local ABI and backend compatibility audit for E2/V0E7 freeze.

Run from the h2-traceability-e1/smart_contracts directory:
    python3 "$HOME/Downloads/e2_e7_freeze_audit.py"

No RPC calls; no transactions; no .env values or credentials read or printed.
Writes one JSON report under smart_contracts/e2_preparation/.
"""
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_abi(path):
    data = json.loads(path.read_text(encoding='utf-8'))
    if isinstance(data, list):
        return data
    return data['abi']


def signature(entry):
    return '{}({})'.format(entry['name'], ','.join(i['type'] for i in entry.get('inputs', [])))


def normalized(abi, entry_type):
    return {signature(e): e for e in abi if e.get('type') == entry_type}


def check(title, ok, detail=''):
    status = 'PASS' if ok else 'REVIEW'
    print(f'[{status}] {title}' + (f': {detail}' if detail else ''))
    findings.append({'check': title, 'status': status, 'detail': detail})
    return ok


smart = Path.cwd()
backend = smart.parent / 'backend'
source = smart / 'contracts' / 'CertificateManagerE7.sol'
artifact = smart / 'artifacts' / 'contracts' / 'CertificateManagerE7.sol' / 'CertificateManagerE7.json'
backend_abi = backend / 'contract_abi.json'
backend_main = backend / 'main.py'
findings = []
print('E2 / V0E7 LOCAL CONTRACT-FREEZE COMPATIBILITY CHECK')
print('READ ONLY: no Sepolia RPC, no signing, no deployment, no .env reads.\n')

if not (source.exists() and artifact.exists() and backend_abi.exists() and backend_main.exists()):
    missing = [str(p) for p in (source, artifact, backend_abi, backend_main) if not p.exists()]
    print('Missing required files:')
    for p in missing:
        print('  ', p)
    print('If E7 artifact is missing, compile using: npx hardhat compile --config hardhat.e7.config.cjs')
    sys.exit(2)

old_abi = load_abi(backend_abi)
new_abi = load_abi(artifact)
old_f, new_f = normalized(old_abi, 'function'), normalized(new_abi, 'function')
old_e, new_e = normalized(old_abi, 'event'), normalized(new_abi, 'event')

for name in ['issueCertificate(string,address,string,uint256)',
             'revokeCertificate(string,string)',
             'getCertificate(string)', 'isValid(string)',
             'addCertifier(address)', 'CERTIFIER_ROLE()', 'hasRole(bytes32,address)']:
    same = name in old_f and name in new_f and (
        [x['type'] for x in old_f[name].get('outputs', [])] ==
        [x['type'] for x in new_f[name].get('outputs', [])]
    )
    check('ABI method ' + name, same, 'same input and output types' if same else 'missing or changed; requires backend update')

for name in ['CertificateIssued(string,address,address,string,uint256,uint256)',
             'CertificateRevoked(string,address,string,uint256)']:
    same = name in old_e and name in new_e and (
        [bool(i.get('indexed', False)) for i in old_e[name]['inputs']] ==
        [bool(i.get('indexed', False)) for i in new_e[name]['inputs']]
    )
    check('Event ABI ' + name, same, 'same indexed topics' if same else 'changed event layout')

text = backend_main.read_text(encoding='utf-8')
source_text = source.read_text(encoding='utf-8')

check('E1 rule gate present in certify route',
      bool(re.search(r'@app\.post\(["\']/?batches/\{batch_id\}/certify', text)
           and 'evaluate_batch_compliance(batch)' in text),
      'This static check does not prove all bypass routes are closed')

check('Backend uses contract_abi.json', 'contract_abi.json' in text,
      'New E7 ABI should be installed only with planned testnet switch')

if 'expireCertificate(' in text:
    check('Legacy expireCertificate use', 'expireCertificate(string)' in new_f,
          'E7 removed this method; migrate or disable legacy route')
else:
    check('Legacy expireCertificate use', True, 'No direct use identified in backend main.py')

# getCertificate tuple order: 0 certificateId; 1 producer; 2 certifier; 3 CID.
for key, expected_index in [('producer', 1), ('certifier', 2)]:
    patterns = re.findall(r'\"' + key + r'\"\s*:\s*arr\[(\d+)\]', text)
    if patterns:
        check('Backend getCertificate ' + key + ' index',
              all(int(p) == expected_index for p in patterns),
              f'expected arr[{expected_index}], found {patterns}')
    else:
        check('Backend getCertificate ' + key + ' index', True,
              'No direct arr[index] mapping identified; manually verify if needed')

check('E7 off-chain rule trust boundary documented',
      'does NOT independently verify' in source_text,
      'Role-holding address can still call contract without FastAPI E1 checks')

print('\nFreeze reference — do not alter this source during E2:')
print('  CertificateManagerE7.sol SHA256:', sha256(source))
print('  Compiled artifact SHA256:     ', sha256(artifact))
print('  Backend ABI SHA256:          ', sha256(backend_abi))
print('\nIMPORTANT: The configured Sepolia contract is still the old deployment until a NEW E7 deployment')
print('is intentionally made and its address/ABI are set in the backend. No switch is performed here.')

report = {
    'checked_at_utc': datetime.now(timezone.utc).isoformat(),
    'scope': 'local static ABI and backend compatibility; not an end-to-end test',
    'contract': 'V0E7 / CertificateManagerE7.sol',
    'optimizer_status': 'confirm from hardhat.e7.config.cjs and build info prior to freeze',
    'source_sha256': sha256(source),
    'compiled_artifact_sha256': sha256(artifact),
    'backend_abi_sha256': sha256(backend_abi),
    'checks': findings,
    'review_count': sum(x['status'] == 'REVIEW' for x in findings),
    'no_transactions_sent': True,
}
out = smart / 'e2_preparation'
out.mkdir(exist_ok=True)
destination = out / 'e2_v0e7_freeze_audit.json'
destination.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
print(f'\nWrote: {destination}')
print('Review flags:', report['review_count'])
