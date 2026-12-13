'use strict';
const { expect } = require('chai');
const { ethers } = require('hardhat');

const CID = 'bafybeigdyrzt5sfp7udm7hu76uhv6n5ev7op6gaxk765n4p6ltzq6dnsiu';
const ID = ethers.id('RFNBO-E5-POLICY-0001');
const DIGEST = ethers.id(CID);
const REASON = 'Audit evidence mismatch';
const INTENSITY = 13_000n;

async function deploy(name) {
  const [admin, certifierA, certifierB, outsider, producer] = await ethers.getSigners();
  const f = await ethers.getContractFactory(name);
  const c = await f.deploy(admin.address);
  await c.waitForDeployment();
  await c.connect(admin).addCertifier(certifierA.address);
  await c.connect(admin).addCertifier(certifierB.address);
  return {c, admin, certifierA, certifierB, outsider, producer};
}

describe('E5 variant correctness and security invariants — LOCAL ONLY', function () {
  for (const [suffix, name, cidInput] of [
    ['V1', 'CertificateManagerE5V1', CID],
    ['V2', 'CertificateManagerE5V2', DIGEST]
  ]) {
    it(`${suffix}: issue, duplicate block, issuer-only revoke, correct validity transition`, async function () {
      const {c, certifierA, certifierB, outsider, producer} = await deploy(name);
      await expect(c.connect(outsider).issueCertificate(ID, producer.address, cidInput, INTENSITY)).to.be.reverted;
      await expect(c.connect(certifierA).issueCertificate(ID, producer.address, cidInput, INTENSITY))
        .to.emit(c,'CertificateIssued');
      expect(await c.isValid(ID)).to.equal(true);
      const cert = await c.getCertificate(ID);
      expect(cert.certifier).to.equal(certifierA.address);
      expect(cert.carbonIntensity).to.equal(INTENSITY);
      await expect(c.connect(certifierB).issueCertificate(ID, producer.address, cidInput, INTENSITY))
        .to.be.revertedWith('Certificate already exists');
      await expect(c.connect(certifierB).revokeCertificate(ID, REASON)).to.be.revertedWith('Not issuing certifier');
      await expect(c.connect(certifierA).revokeCertificate(ID, REASON)).to.emit(c,'CertificateRevoked');
      expect(await c.isValid(ID)).to.equal(false);
      await expect(c.connect(certifierA).revokeCertificate(ID, REASON)).to.be.revertedWith('Certificate not active');
    });
  }

  for (const [suffix, name, reasonArg] of [
    ['V3', 'CertificateManagerE5V3', REASON],
    ['V4', 'CertificateManagerE5V4', ethers.id(REASON)]
  ]) {
    it(`${suffix}: status/hash only, event evidence, issuer identity bound, and admin override`, async function () {
      const {c, admin, certifierA, certifierB, outsider, producer} = await deploy(name);
      await expect(c.connect(outsider).issueCertificate(ID, producer.address, DIGEST, INTENSITY)).to.be.reverted;
      await expect(c.connect(certifierA).issueCertificate(ID, producer.address, DIGEST, INTENSITY))
        .to.emit(c, 'CertificateIssued');
      const record = await c.getRecord(ID);
      expect(record.recordHash).to.not.equal(ethers.ZeroHash);
      expect(record.status).to.equal(1n);
      expect(await c.isValid(ID)).to.equal(true);
      await expect(c.connect(certifierB).revokeCertificate(ID, certifierA.address,
        producer.address, DIGEST, INTENSITY, reasonArg)).to.be.revertedWith('Not issuing certifier');
      await expect(c.connect(certifierA).revokeCertificate(ID, certifierA.address,
        producer.address, DIGEST, INTENSITY + 1n, reasonArg)).to.be.revertedWith('Record hash mismatch');
      await expect(c.connect(admin).revokeCertificate(ID, certifierA.address,
        producer.address, DIGEST, INTENSITY, reasonArg)).to.emit(c,'CertificateRevoked');
      expect(await c.isValid(ID)).to.equal(false);
      expect((await c.getRecord(ID)).status).to.equal(2n);
      await expect(c.connect(certifierA).revokeCertificate(ID, certifierA.address,
        producer.address, DIGEST, INTENSITY, reasonArg)).to.be.revertedWith('Certificate not active');
    });
  }

  it('V3: revocation event contains plain reason; issuer cannot spoof identity', async function () {
    const {c, certifierA, certifierB, producer} = await deploy('CertificateManagerE5V3');
    await c.connect(certifierA).issueCertificate(ID, producer.address, DIGEST, INTENSITY);
    await expect(c.connect(certifierA).revokeCertificate(ID, certifierB.address,
      producer.address, DIGEST, INTENSITY, REASON)).to.be.revertedWith('Not issuing certifier');
    await expect(c.connect(certifierA).revokeCertificate(ID, certifierA.address,
      producer.address, DIGEST, INTENSITY, REASON))
      .to.emit(c,'CertificateRevoked').withArgs(ID, certifierA.address, REASON, anyTimestamp());
  });

  it('V4: revocation requires nonzero reason digest', async function () {
    const {c, certifierA, producer} = await deploy('CertificateManagerE5V4');
    await c.connect(certifierA).issueCertificate(ID, producer.address, DIGEST, INTENSITY);
    await expect(c.connect(certifierA).revokeCertificate(ID, certifierA.address,
      producer.address, DIGEST, INTENSITY, ethers.ZeroHash)).to.be.revertedWith('Invalid reason digest');
  });
});

// Avoid importing an additional matcher package just for the timestamp argument.
function anyTimestamp() { return () => true; }
