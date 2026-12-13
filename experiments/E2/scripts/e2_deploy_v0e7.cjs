/**
 * E2: Deploy frozen V0E7 CertificateManager to Sepolia and grant the deployer
 * CERTIFIER_ROLE. Does NOT switch the backend, issue certificates or revoke.
 * Run from h2-traceability-e1/smart_contracts:
 *   node "$HOME/Downloads/e2_deploy_v0e7.cjs"
 * Re-runs resume from the local record rather than deploying a second copy.
 */
'use strict';
const fs = require('fs');
const path = require('path');
const crypto = require('crypto');

const cwd = process.cwd();
const read = (p) => fs.readFileSync(p);
const sha = (p) => crypto.createHash('sha256').update(read(p)).digest('hex');
const expected = {
  source: '9cad74a9db786de18cfa8bbd092b4cb089427c72896eb17d80baaad857d358f3',
  artifact: '9f3e7072251a26efdb70211cdefac9592c0bfd8dfcaf37c82e9b897cc1784d2a',
  admin: '0x7623884bE7F1677b57C0441b74842c819E1bA623',
};
const source = path.join(cwd, 'contracts/CertificateManagerE7.sol');
const artifactPath = path.join(cwd, 'artifacts/contracts/CertificateManagerE7.sol/CertificateManagerE7.json');
const recordDir = path.join(cwd, 'e2_preparation');
const recordPath = path.join(recordDir, 'e2_v0e7_deployment.json');
const ensure = (ok, msg) => { if (!ok) throw new Error(msg); };
const fail = (e) => {
  // Provider exceptions may embed full URLs containing secret RPC API keys.
  console.error('STOP:', e?.shortMessage || e?.code || e?.name || 'Unexpected error');
  console.error('If a transaction was submitted, check e2_preparation/e2_v0e7_deployment.json before running again.');
  process.exitCode = 1;
};

(async () => {
  ensure(fs.existsSync(source) && fs.existsSync(artifactPath), 'Run from smart_contracts; frozen E7 source/artifact not found');
  ensure(sha(source) === expected.source, 'Frozen source hash changed; deployment blocked');
  ensure(sha(artifactPath) === expected.artifact, 'Frozen artifact hash changed; deployment blocked');

  const dotenv = require(path.join(cwd, 'node_modules/dotenv'));
  for (const file of [path.join(cwd, '.env'), path.join(cwd, '../backend/.env')]) {
    if (fs.existsSync(file)) dotenv.config({path:file, quiet:true, override:false});
  }
  const ethers = require(path.join(cwd, 'node_modules/ethers'));
  const rpc = process.env.E2_RPC_URL || process.env.RPC_URL || process.env.INFURA_URL || process.env.SEPOLIA_RPC_URL;
  const secret = process.env.PRIVATE_KEY || process.env.SEPOLIA_PRIVATE_KEY;
  ensure(rpc && /^https?:\/\//.test(rpc), 'Sepolia RPC not configured in existing .env');
  ensure(secret && /^(0x)?[a-f\d]{64}$/i.test(secret), 'Existing private key absent or invalid (do not share key)');
  const provider = new ethers.JsonRpcProvider(rpc);
  ensure((await provider.getNetwork()).chainId === 11155111n, 'Wrong network; Sepolia only');
  const signer = new ethers.Wallet(secret.startsWith('0x') ? secret : '0x'+secret, provider);
  ensure(signer.address.toLowerCase() === expected.admin.toLowerCase(), 'Admin wallet differs from approved preflight');
  const artifact = JSON.parse(read(artifactPath));
  const adminRole = ethers.ZeroHash;
  console.log('Frozen E7 hash: PASS');
  console.log('Sepolia chain: 11155111');
  console.log('Administrator / initial certifier:', signer.address);

  fs.mkdirSync(recordDir, {recursive:true});
  let record = fs.existsSync(recordPath) ? JSON.parse(read(recordPath)) : null;
  let contract;
  if (record) {
    ensure(record.chainId === 11155111 && record.contractAddress, 'Prior deployment record incomplete; investigate manually');
    console.log('Existing deployment record detected. No second deployment will be attempted.');
    contract = new ethers.Contract(record.contractAddress, artifact.abi, signer);
    ensure((await provider.getCode(record.contractAddress)) !== '0x', 'Recorded contract has no bytecode');
  } else {
    const balance = await provider.getBalance(signer.address);
    ensure(balance > 0n, 'No Sepolia ETH available for transactions');
    const factory = new ethers.ContractFactory(artifact.abi, artifact.bytecode, signer);
    console.log('Sending E7 deployment to Sepolia...');
    contract = await factory.deploy(signer.address);
    const tx = contract.deploymentTransaction();
    const address = await contract.getAddress();
    record = {
      chainId:11155111,
      contractName:'CertificateManagerE7',
      contractAddress:address,
      administrator:signer.address,
      sourceSha256:expected.source,
      artifactSha256:expected.artifact,
      deploymentTx:tx.hash,
      deploymentSubmittedAtUTC:new Date().toISOString(),
    };
    fs.writeFileSync(recordPath, JSON.stringify(record,null,2)+'\n', {mode:0o600});
    console.log('Deployment transaction:', tx.hash);
    console.log('Contract address (pending confirmation):', address);
    const receipt = await tx.wait(1);
    ensure(receipt?.status === 1, 'Deployment receipt not successful');
    record.deploymentBlock = receipt.blockNumber;
    record.deploymentGasUsed = receipt.gasUsed.toString();
    fs.writeFileSync(recordPath, JSON.stringify(record,null,2)+'\n');
  }

  // Verify deployed code and privileges before changing any role.
  ensure((await provider.getCode(record.contractAddress)) !== '0x', 'No runtime bytecode at contract address');
  ensure(await contract.hasRole(adminRole, signer.address), 'Expected deployer lacks DEFAULT_ADMIN_ROLE');
  const certifierRole = await contract.CERTIFIER_ROLE();
  if (!(await contract.hasRole(certifierRole, signer.address))) {
    console.log('Sending one addCertifier transaction...');
    const tx = await contract.addCertifier(signer.address);
    record.certifierGrantTx = tx.hash;
    fs.writeFileSync(recordPath, JSON.stringify(record,null,2)+'\n');
    console.log('Certifier-grant transaction:', tx.hash);
    const receipt = await tx.wait(1);
    ensure(receipt?.status === 1, 'Role-grant receipt was not successful');
    record.certifierGrantBlock = receipt.blockNumber;
    record.certifierGrantGasUsed = receipt.gasUsed.toString();
    fs.writeFileSync(recordPath, JSON.stringify(record,null,2)+'\n');
  }
  ensure(await contract.hasRole(certifierRole, signer.address), 'CERTIFIER_ROLE assignment could not be verified');
  console.log('\nPASS — E7 contract deployed, administrator and initial certifier verified.');
  console.log('Contract:', record.contractAddress);
  console.log('Deployment transaction:', record.deploymentTx);
  console.log('Deployment block:', record.deploymentBlock || '(record not available)');
  console.log('Deployment gas:', record.deploymentGasUsed || '(record not available)');
  console.log('Record:', recordPath);
  console.log('Backend was NOT switched. No certificate issued or revoked.');
})().catch(fail);
