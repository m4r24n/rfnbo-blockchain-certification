/**
 * E2 V0E7: Sepolia deployment preflight (read-only).
 * Run from h2-traceability-e1/smart_contracts:
 *   node "$HOME/Downloads/e2_sepolia_deployment_preflight.cjs"
 *
 * No contract deployment, signing, transaction submission, ABI edits or writes.
 * No RPC URL, API key or private key is printed or written to a report.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const cwd = process.cwd();
const source = path.join(cwd, 'contracts/CertificateManagerE7.sol');
const artifactPath = path.join(cwd, 'artifacts/contracts/CertificateManagerE7.sol/CertificateManagerE7.json');
const backendAbi = path.join(cwd, '../backend/contract_abi.json');
const EXPECTED = {
  source: '9cad74a9db786de18cfa8bbd092b4cb089427c72896eb17d80baaad857d358f3',
  artifact: '9f3e7072251a26efdb70211cdefac9592c0bfd8dfcaf37c82e9b897cc1784d2a',
  backendAbi: '96e34db74888a7e51a90edd49f492b1533e282bb6cf896cd522b54380b9b93c1'
};
const sha256 = (filename) => crypto.createHash('sha256').update(fs.readFileSync(filename)).digest('hex');
const stop = (msg) => { console.error(`STOP: ${msg}`); process.exitCode = 1; };

(async () => {
  console.log('E2 V0E7 SEPOLIA DEPLOYMENT PREFLIGHT — READ ONLY');
  console.log('No blockchain writes, no contract switch, no secrets printed.\n');
  for (const [label, filename, expected] of [
    ['E7 Solidity source', source, EXPECTED.source],
    ['Compiled E7 artifact', artifactPath, EXPECTED.artifact],
    ['Current backend ABI (legacy)', backendAbi, EXPECTED.backendAbi],
  ]) {
    if (!fs.existsSync(filename)) return stop(`${label} missing: ${filename}`);
    const actual = sha256(filename);
    console.log(`${actual === expected ? 'PASS' : 'FAIL'} ${label} SHA256`);
    if (actual !== expected) return stop('Frozen file differs from the audited version; do not deploy.');
  }

  // Load existing local configuration without overwriting any environment settings.
  const dotenv = require(path.join(cwd, 'node_modules/dotenv'));
  for (const envPath of [path.join(cwd, '.env'), path.join(cwd, '../backend/.env')]) {
    if (fs.existsSync(envPath)) dotenv.config({ path: envPath, quiet: true, override: false });
  }
  const ethers = require(path.join(cwd, 'node_modules/ethers'));
  const rpc = process.env.E2_RPC_URL || process.env.RPC_URL || process.env.INFURA_URL || process.env.SEPOLIA_RPC_URL;
  const key = process.env.PRIVATE_KEY || process.env.SEPOLIA_PRIVATE_KEY;
  if (!rpc || !/^https?:\/\//.test(rpc)) {
    return stop('No valid Sepolia RPC configured. Use an existing RPC_URL or INFURA_URL in .env (do not share it).');
  }
  if (!key || !/^(0x)?[a-fA-F0-9]{64}$/.test(key)) {
    return stop('No valid deployer PRIVATE_KEY in existing .env; no key was printed. Do not paste it into chat.');
  }

  const provider = new ethers.JsonRpcProvider(rpc);
  const chain = await provider.getNetwork();
  console.log(`\nNetwork chain ID: ${chain.chainId}`);
  if (chain.chainId !== 11155111n) return stop('RPC is NOT Sepolia (11155111).');
  const wallet = new ethers.Wallet(key.startsWith('0x') ? key : `0x${key}`, provider);
  console.log(`Deployer / proposed administrator address: ${wallet.address}`);
  const balanceWei = await provider.getBalance(wallet.address);
  console.log(`Balance: ${ethers.formatEther(balanceWei)} Sepolia ETH`);

  const artifact = JSON.parse(fs.readFileSync(artifactPath, 'utf8'));
  const constructor = artifact.abi.find((x) => x.type === 'constructor');
  if (!constructor || constructor.inputs.length !== 1 || constructor.inputs[0].type !== 'address') {
    return stop('Unexpected constructor; expected constructor(address administrator).');
  }
  const factory = new ethers.ContractFactory(artifact.abi, artifact.bytecode, wallet);
  const deployRequest = await factory.getDeployTransaction(wallet.address);
  const gas = await provider.estimateGas({ ...deployRequest, from: wallet.address });
  const fees = await provider.getFeeData();
  const maxPerGas = fees.maxFeePerGas ?? fees.gasPrice;
  console.log(`Estimated deployment gas: ${gas.toString()} gas`);
  if (maxPerGas != null) {
    console.log(`Estimated upper-bound deployment fee: ${ethers.formatEther(gas * maxPerGas)} Sepolia ETH`);
    console.log(`Estimated max fee per gas: ${ethers.formatUnits(maxPerGas, 'gwei')} gwei`);
    console.log(`Balance covers estimated deployment fee: ${balanceWei > gas * maxPerGas ? 'YES' : 'NO'}`);
  } else {
    console.log('RPC did not provide fee data; fee coverage not verified.');
  }
  console.log('\nPASS: read-only deployment preflight completed.');
  console.log('The contract has NOT been deployed.');
  console.log('The selected administrator must subsequently assign CERTIFIER_ROLE via a separate transaction.');
})().catch((error) => {
  const safe = String(error?.shortMessage || error?.code || error?.name || 'Unknown error');
  // Avoid full RPC errors, which may include sensitive endpoint/API-key material.
  console.error('Preflight failed:', safe);
  process.exitCode = 1;
});
