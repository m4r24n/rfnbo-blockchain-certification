'use strict';
// Local Hardhat gas ablation only. No remote network is configured in hardhat.e5.config.cjs.
const fs = require('fs');
const path = require('path');
const { ethers } = require('hardhat');

const N = 10; // Equal-length, independent, fresh certificate IDs for every variant.
const CID = 'bafybeigdyrzt5sfp7udm7hu76uhv6n5ev7op6gaxk765n4p6ltzq6dnsiu';
const REASON = 'Evidence mismatch during audit';
const INTENSITY = 13_000n;

const VARIANTS = [
  { code: 'V0', name: 'CertificateManager', constructorAdmin: false, kind: 'string' },
  { code: 'V0E7', name: 'CertificateManagerE7', constructorAdmin: true, kind: 'string' },
  { code: 'V1', name: 'CertificateManagerE5V1', constructorAdmin: true, kind: 'hash+cid' },
  { code: 'V2', name: 'CertificateManagerE5V2', constructorAdmin: true, kind: 'hash+digest' },
  { code: 'V3', name: 'CertificateManagerE5V3', constructorAdmin: true, kind: 'thin+reason' },
  { code: 'V4', name: 'CertificateManagerE5V4', constructorAdmin: true, kind: 'thin+digest' }
];
const median = arr => {
  const a = [...arr].sort((x, y) => x - y);
  return a.length % 2 ? a[(a.length - 1) / 2] : (a[a.length / 2 - 1] + a[a.length / 2]) / 2;
};
const mean = arr => arr.reduce((a, b) => a + b, 0) / arr.length;
const round = (x, decimals = 2) => Number(x.toFixed(decimals));
const saving = (value, baseline) => round((1 - value / baseline) * 100);
const csvCell = x => '"' + String(x).replaceAll('"', '""') + '"';

async function main() {
  const network = await ethers.provider.getNetwork();
  if (network.chainId !== 31337n) {
    throw new Error('REFUSING to run: E5 benchmark requires the local Hardhat chain (31337).');
  }
  const [admin, certifier, , , producer] = await ethers.getSigners();
  const rows = [];
  const summaries = [];
  for (const v of VARIANTS) {
    const Factory = await ethers.getContractFactory(v.name);
    const contract = v.constructorAdmin
      ? await Factory.connect(admin).deploy(admin.address)
      : await Factory.connect(admin).deploy();
    const deploymentReceipt = await contract.deploymentTransaction().wait();
    const roleReceipt = await (await contract.connect(admin).addCertifier(certifier.address)).wait();
    const deploymentGas = Number(deploymentReceipt.gasUsed);
    const enrollmentGas = Number(roleReceipt.gasUsed);
    rows.push({ variant: v.code, operation: 'deploy', trial: 0, gas: deploymentGas });
    rows.push({ variant: v.code, operation: 'add_certifier', trial: 0, gas: enrollmentGas });

    for (let trial = 1; trial <= N; trial++) {
      const rawId = `RFNBO-E5-${String(trial).padStart(6, '0')}`;
      const hashedId = ethers.id(rawId);
      const digest = ethers.id(CID);
      const reasonDigest = ethers.id(REASON);
      let issueArgs, revokeArgs, lookupKey;
      switch (v.kind) {
        case 'string':
          issueArgs = [rawId, producer.address, CID, INTENSITY];
          revokeArgs = [rawId, REASON];
          lookupKey = rawId;
          break;
        case 'hash+cid':
          issueArgs = [hashedId, producer.address, CID, INTENSITY];
          revokeArgs = [hashedId, REASON];
          lookupKey = hashedId;
          break;
        case 'hash+digest':
          issueArgs = [hashedId, producer.address, digest, INTENSITY];
          revokeArgs = [hashedId, REASON];
          lookupKey = hashedId;
          break;
        case 'thin+reason':
          issueArgs = [hashedId, producer.address, digest, INTENSITY];
          revokeArgs = [hashedId, certifier.address, producer.address, digest, INTENSITY, REASON];
          lookupKey = hashedId;
          break;
        case 'thin+digest':
          issueArgs = [hashedId, producer.address, digest, INTENSITY];
          revokeArgs = [hashedId, certifier.address, producer.address, digest, INTENSITY, reasonDigest];
          lookupKey = hashedId;
          break;
        default: throw new Error(`Unknown kind: ${v.kind}`);
      }
      const issuance = await (await contract.connect(certifier).issueCertificate(...issueArgs)).wait();
      if (issuance.status !== 1 || !(await contract.isValid(lookupKey))) {
        throw new Error(`Issue failed: ${v.code} trial ${trial}`);
      }
      const revocation = await (await contract.connect(certifier).revokeCertificate(...revokeArgs)).wait();
      if (revocation.status !== 1 || await contract.isValid(lookupKey)) {
        throw new Error(`Revoke failed: ${v.code} trial ${trial}`);
      }
      rows.push({ variant: v.code, operation: 'issue', trial, gas: Number(issuance.gasUsed) });
      rows.push({ variant: v.code, operation: 'revoke', trial, gas: Number(revocation.gasUsed) });
    }

    for (const operation of ['deploy', 'add_certifier', 'issue', 'revoke']) {
      const values = rows.filter(r => r.variant === v.code && r.operation === operation).map(r => r.gas);
      summaries.push({variant: v.code, contract: v.name, operation, n: values.length,
        min_gas: Math.min(...values), median_gas: median(values), mean_gas: round(mean(values)),
        max_gas: Math.max(...values)});
    }
    console.log(`${v.code.padEnd(5)} deploy=${deploymentGas} issue median=${summaries.find(s=>s.variant===v.code && s.operation==='issue').median_gas} revoke median=${summaries.find(s=>s.variant===v.code && s.operation==='revoke').median_gas}`);
  }

  for (const s of summaries) {
    const baseline = summaries.find(row => row.variant === 'V0' && row.operation === s.operation);
    const secure = summaries.find(row => row.variant === 'V0E7' && row.operation === s.operation);
    s.saving_vs_V0_percent = saving(s.median_gas, baseline.median_gas);
    s.saving_vs_V0E7_percent = saving(s.median_gas, secure.median_gas);
  }
  const outdir = path.join(process.cwd(), 'e5_results');
  fs.mkdirSync(outdir, {recursive:true});
  const headers = ['variant','contract','operation','n','min_gas','median_gas','mean_gas','max_gas','saving_vs_V0_percent','saving_vs_V0E7_percent'];
  const rawHeaders = ['variant','operation','trial','gas'];
  fs.writeFileSync(path.join(outdir, 'e5_gas_summary.csv'),
    headers.join(',') + '\n' + summaries.map(s=>headers.map(h=>csvCell(s[h])).join(',')).join('\n')+'\n');
  fs.writeFileSync(path.join(outdir, 'e5_gas_raw.csv'),
    rawHeaders.join(',') + '\n' + rows.map(r=>rawHeaders.map(h=>csvCell(r[h])).join(',')).join('\n')+'\n');
  fs.writeFileSync(path.join(outdir, 'e5_manifest.json'), JSON.stringify({
    method: 'Fresh certificate ID per trial; issue followed by revoke on same local Hardhat chain',
    chainId: network.chainId.toString(), iterations_per_variant: N,
    fixed_inputs: { id_example:'RFNBO-E5-000001', CID, reason:REASON, carbonIntensityMilli:INTENSITY.toString() },
    baseline: 'V0 = archived original CertificateManager; V0E7 = independently security-corrected baseline',
    experimental_caveats: [
      'V1-V4 derive from E7 governance, not the insecure original V0; both baselines are reported.',
      'V1 hashes ID off-chain and removes ability to recover the raw ID from chain storage.',
      'V2-V4 store only CID digest, NOT a retrievable full CID; application must maintain digest-to-CID resolution.',
      'V3-V4 require authenticated original issuance metadata to be supplied again when revoking.',
      'V3-V4 may require historical event availability and indexers for retrieval.',
      'V4 stores the reason digest only; full reason must be preserved elsewhere (e.g. IPFS) and hash verified.',
      'These are local, deterministic gas values, not measured Sepolia latency or fiat costs.',
      'No E5 variant is deployed or plugged into FastAPI automatically.'
    ], summaries
  }, null, 2) + '\n');
  console.log('\nWrote:', path.join(outdir, 'e5_gas_summary.csv'));
  console.log('Wrote:', path.join(outdir, 'e5_gas_raw.csv'));
  console.log('Wrote:', path.join(outdir, 'e5_manifest.json'));
  console.log('Do NOT select a production variant before reviewing the policy and retrieval trade-offs.');
}

main().catch(err => { console.error(err); process.exitCode = 1; });
