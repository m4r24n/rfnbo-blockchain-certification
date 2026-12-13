const { expect } = require("chai");
const { ethers } = require("hardhat");
const { loadFixture } = require("@nomicfoundation/hardhat-network-helpers");

const ID = "RFNBO-E7-0001";
const CID = "bafybeigdyrzt5sfp7udm7hu76uhv6n5ev7op6gaxk765n4p6ltzq6dnsiu";
const INTENSITY = 13000n; // 13.000 gCO2eq/MJ

async function fixture() {
  const [admin, certifierA, certifierB, outsider, producer] = await ethers.getSigners();
  const Factory = await ethers.getContractFactory("CertificateManagerE7");
  const contract = await Factory.deploy(admin.address);
  await contract.waitForDeployment();
  await contract.connect(admin).addCertifier(certifierA.address);
  await contract.connect(admin).addCertifier(certifierB.address);
  return { contract, admin, certifierA, certifierB, outsider, producer };
}

async function issue(c, signer, producer, id = ID, cid = CID, intensity = INTENSITY) {
  return c.connect(signer).issueCertificate(id, producer.address, cid, intensity);
}

describe("E7 — AccessControl-only CertificateManager", function () {
  it("deploys with precisely one governance model", async function () {
    const { contract, admin, certifierA } = await loadFixture(fixture);
    expect(await contract.hasRole(await contract.DEFAULT_ADMIN_ROLE(), admin.address)).to.equal(true);
    expect(await contract.hasRole(await contract.CERTIFIER_ROLE(), certifierA.address)).to.equal(true);
    expect(contract.interface.hasFunction("owner")).to.equal(false);
  });

  it("rejects zero administrator", async function () {
    const Factory = await ethers.getContractFactory("CertificateManagerE7");
    await expect(Factory.deploy(ethers.ZeroAddress)).to.be.revertedWith("Zero administrator");
  });

  it("only admin can add certifier (including inherited grantRole)", async function () {
    const { contract, outsider, certifierA } = await loadFixture(fixture);
    await expect(contract.connect(outsider).addCertifier(outsider.address)).to.be.reverted;
    await expect(contract.connect(outsider).grantRole(await contract.CERTIFIER_ROLE(), outsider.address)).to.be.reverted;
    await expect(contract.connect(certifierA).grantRole(await contract.CERTIFIER_ROLE(), outsider.address)).to.be.reverted;
  });

  it("rejects zero certifier", async function () {
    const { contract, admin } = await loadFixture(fixture);
    await expect(contract.connect(admin).addCertifier(ethers.ZeroAddress)).to.be.revertedWith("Zero certifier");
  });

  it("admin can remove a certifier; removed user cannot issue", async function () {
    const { contract, admin, certifierA, producer } = await loadFixture(fixture);
    await contract.connect(admin).removeCertifier(certifierA.address);
    expect(await contract.hasRole(await contract.CERTIFIER_ROLE(), certifierA.address)).to.equal(false);
    await expect(issue(contract, certifierA, producer)).to.be.reverted;
  });

  it("inherited revokeRole remains admin-gated", async function () {
    const { contract, outsider, certifierA } = await loadFixture(fixture);
    await expect(contract.connect(outsider).revokeRole(await contract.CERTIFIER_ROLE(), certifierA.address)).to.be.reverted;
  });

  it("rejects issuing by non-certifier", async function () {
    const { contract, outsider, producer } = await loadFixture(fixture);
    await expect(issue(contract, outsider, producer)).to.be.reverted;
  });

  it("issues successfully and stores declared fixed-point carbon intensity", async function () {
    const { contract, certifierA, producer } = await loadFixture(fixture);
    await issue(contract, certifierA, producer);
    const cert = await contract.getCertificate(ID);
    expect(cert[0]).to.equal(ID);
    expect(cert[1]).to.equal(producer.address);
    expect(cert[2]).to.equal(certifierA.address);
    expect(cert[3]).to.equal(CID);
    expect(cert[4]).to.equal(INTENSITY);
    expect(cert[6]).to.equal(0n);
    expect(await contract.isValid(ID)).to.equal(true);
  });

  it("emits an issuance event attributable to each of two certifier addresses", async function () {
    const { contract, certifierA, certifierB, producer } = await loadFixture(fixture);
    for (const [who, id] of [[certifierA, "cert-a"], [certifierB, "cert-b"]]) {
      const receipt = await (await issue(contract, who, producer, id)).wait();
      const parsed = receipt.logs.map(log => { try { return contract.interface.parseLog(log); } catch { return null; } })
        .find(log => log && log.name === "CertificateIssued");
      expect(parsed, "issuance log missing").to.not.equal(undefined);
      expect(parsed.args.certifier).to.equal(who.address);
      expect(parsed.args.producer).to.equal(producer.address);
      expect(parsed.args.carbonIntensity).to.equal(INTENSITY);
      expect(parsed.args.certificateId.hash).to.equal(ethers.id(id));
    }
  });

  it("rejects duplicate certificate ID even if issued by a different certifier", async function () {
    const { contract, certifierA, certifierB, producer } = await loadFixture(fixture);
    await issue(contract, certifierA, producer);
    await expect(issue(contract, certifierB, producer)).to.be.revertedWith("Certificate already exists");
  });

  it("rejects empty and oversized IDs", async function () {
    const { contract, certifierA, producer } = await loadFixture(fixture);
    await expect(issue(contract, certifierA, producer, "")).to.be.revertedWith("Invalid ID");
    await expect(issue(contract, certifierA, producer, "x".repeat(129))).to.be.revertedWith("Invalid ID");
  });

  it("rejects zero producer", async function () {
    const { contract, certifierA } = await loadFixture(fixture);
    await expect(contract.connect(certifierA).issueCertificate(ID, ethers.ZeroAddress, CID, INTENSITY))
      .to.be.revertedWith("Zero producer");
  });

  it("rejects empty and oversized evidence CID", async function () {
    const { contract, certifierA, producer } = await loadFixture(fixture);
    await expect(issue(contract, certifierA, producer, ID, "")).to.be.revertedWith("Invalid CID");
    await expect(issue(contract, certifierA, producer, ID, "x".repeat(129))).to.be.revertedWith("Invalid CID");
  });

  it("accepts declared carbon boundary and rejects greater values", async function () {
    const { contract, certifierA, producer } = await loadFixture(fixture);
    expect(await contract.MAX_CARBON_INTENSITY_MILLI()).to.equal(28200n);
    await issue(contract, certifierA, producer, "boundary", CID, 28200n);
    await expect(issue(contract, certifierA, producer, "excess", CID, 28201n))
      .to.be.revertedWith("Carbon intensity out of range");
  });

  it("unknown certificates are invalid; retrieval reverts", async function () {
    const { contract } = await loadFixture(fixture);
    expect(await contract.isValid("unknown")).to.equal(false);
    await expect(contract.getCertificate("unknown")).to.be.revertedWith("Certificate not found");
  });

  it("unauthorized user cannot revoke", async function () {
    const { contract, certifierA, outsider, producer } = await loadFixture(fixture);
    await issue(contract, certifierA, producer);
    await expect(contract.connect(outsider).revokeCertificate(ID, "withdrawn"))
      .to.be.revertedWith("Not authorized to revoke");
  });

  it("second certifier cannot revoke first certifier's record", async function () {
    const { contract, certifierA, certifierB, producer } = await loadFixture(fixture);
    await issue(contract, certifierA, producer);
    await expect(contract.connect(certifierB).revokeCertificate(ID, "withdrawn"))
      .to.be.revertedWith("Not issuing certifier");
  });

  it("rejects revocation of unknown certificate", async function () {
    const { contract, certifierA } = await loadFixture(fixture);
    await expect(contract.connect(certifierA).revokeCertificate("unknown", "withdrawn"))
      .to.be.revertedWith("Certificate not found");
  });

  it("rejects blank and excessive revocation reasons", async function () {
    const { contract, certifierA, producer } = await loadFixture(fixture);
    await issue(contract, certifierA, producer);
    await expect(contract.connect(certifierA).revokeCertificate(ID, ""))
      .to.be.revertedWith("Invalid reason");
    await expect(contract.connect(certifierA).revokeCertificate(ID, "x".repeat(257)))
      .to.be.revertedWith("Invalid reason");
  });

  it("revokes and emits event with certifier attribution; second revoke reverts", async function () {
    const { contract, certifierA, producer } = await loadFixture(fixture);
    await issue(contract, certifierA, producer);
    await expect(contract.connect(certifierA).revokeCertificate(ID, "withdrawn"))
      .to.emit(contract, "CertificateRevoked");
    const cert = await contract.getCertificate(ID);
    expect(cert[6]).to.equal(1n);
    expect(cert[7]).to.equal("withdrawn");
    expect(await contract.isValid(ID)).to.equal(false);
    await expect(contract.connect(certifierA).revokeCertificate(ID, "again"))
      .to.be.revertedWith("Certificate not active");
  });

  it("administrator can revoke a certificate from either certifier", async function () {
    const { contract, admin, certifierB, producer } = await loadFixture(fixture);
    await issue(contract, certifierB, producer);
    await contract.connect(admin).revokeCertificate(ID, "admin withdrawal");
    expect(await contract.isValid(ID)).to.equal(false);
  });

  it("deterministic ID-input boundary suite (24 independent IDs)", async function () {
    const { contract, certifierA, producer } = await loadFixture(fixture);
    for (let i = 0; i < 24; i++) {
      const id = `E7-ID-${i}-${ethers.id(`seed-${i}`).slice(2, 14)}`;
      await issue(contract, certifierA, producer, id);
      expect(await contract.isValid(id)).to.equal(true);
      await expect(issue(contract, certifierA, producer, id)).to.be.revertedWith("Certificate already exists");
    }
  });
});


describe("E7 required supplementary tests", function () {

  this.timeout(180000);

  // Reproducible seeded pseudo-random input generator.
  const SEED = 20261207;
  let state = SEED >>> 0;

  function randomInt(max) {
    state = (
      Math.imul(1664525, state) + 1013904223
    ) >>> 0;
    return state % max;
  }

  function randomString(length) {
    const alphabet =
      "ABCDEFGHIJKLMNOPQRSTUVWXYZ" +
      "abcdefghijklmnopqrstuvwxyz0123456789";

    let result = "";

    for (let i = 0; i < length; i++) {
      result += alphabet[randomInt(alphabet.length)];
    }

    return result;
  }

  function getEvent(contract, receipt, name) {
    return receipt.logs
      .map(log => {
        try {
          return contract.interface.parseLog(log);
        } catch {
          return null;
        }
      })
      .find(log => log && log.name === name);
  }

  // Requirement 1: missing removeCertifier revert path.

  it("rejects unauthorized removeCertifier calls", async function () {

    const {
      contract, outsider, certifierA, certifierB
    } = await loadFixture(fixture);

    const role = await contract.CERTIFIER_ROLE();

    await expect(
      contract.connect(outsider)
        .removeCertifier(certifierA.address)
    ).to.be.reverted;

    await expect(
      contract.connect(certifierA)
        .removeCertifier(certifierB.address)
    ).to.be.reverted;

    expect(
      await contract.hasRole(role, certifierA.address)
    ).to.equal(true);

    expect(
      await contract.hasRole(role, certifierB.address)
    ).to.equal(true);
  });

  // Requirement 2: reproducible randomized ID testing.

  it("fuzz-tests valid and invalid certificate ID lengths", async function () {

    const {
      contract, certifierA, producer
    } = await loadFixture(fixture);

    state = SEED;

    const lengths = [0, 1, 127, 128, 129, 256];

    for (let i = 0; i < 24; i++) {
      lengths.push(1 + randomInt(180));
    }

    let accepted = 0;
    let rejected = 0;

    const used = new Set();

    for (const length of lengths) {

      let id = randomString(length);

      if (length > 0 && length <= 128) {

        while (used.has(id)) {
          id = randomString(length);
        }

        used.add(id);

        await issue(
          contract, certifierA, producer, id
        );

        expect(
          await contract.isValid(id)
        ).to.equal(true);

        expect(
          (await contract.getCertificate(id))[0]
        ).to.equal(id);

        accepted++;

      } else {

        await expect(
          issue(contract, certifierA, producer, id)
        ).to.be.revertedWith("Invalid ID");

        rejected++;
      }
    }

    console.log(
      `    ID fuzz: seed=${SEED}, ` +
      `accepted=${accepted}, rejected=${rejected}`
    );
  });

  it("fuzz-tests valid and invalid evidence CID string lengths", async function () {

    const {
      contract, certifierA, producer
    } = await loadFixture(fixture);

    state = SEED + 1;

    const lengths = [0, 1, 127, 128, 129, 256];

    for (let i = 0; i < 24; i++) {
      lengths.push(1 + randomInt(180));
    }

    let accepted = 0;
    let rejected = 0;

    for (let i = 0; i < lengths.length; i++) {

      const length = lengths[i];
      const id = `E7-CID-FUZZ-${i}`;
      const cid = randomString(length);

      if (length > 0 && length <= 128) {

        await issue(
          contract, certifierA, producer, id, cid
        );

        const cert = await contract.getCertificate(id);

        expect(cert[3]).to.equal(cid);

        accepted++;

      } else {

        await expect(
          issue(
            contract, certifierA, producer, id, cid
          )
        ).to.be.revertedWith("Invalid CID");

        expect(
          await contract.isValid(id)
        ).to.equal(false);

        rejected++;
      }
    }

    console.log(
      `    CID fuzz: seed=${SEED + 1}, ` +
      `accepted=${accepted}, rejected=${rejected}`
    );
  });

  it("fuzz-tests valid and invalid revocation reason lengths", async function () {

    const {
      contract, certifierA, producer
    } = await loadFixture(fixture);

    state = SEED + 2;

    const lengths = [0, 1, 255, 256, 257, 512];

    for (let i = 0; i < 24; i++) {
      lengths.push(1 + randomInt(360));
    }

    let accepted = 0;
    let rejected = 0;

    for (let i = 0; i < lengths.length; i++) {

      const length = lengths[i];
      const id = `E7-REASON-FUZZ-${i}`;
      const reason = randomString(length);

      await issue(
        contract, certifierA, producer, id
      );

      if (length > 0 && length <= 256) {

        await contract.connect(certifierA)
          .revokeCertificate(id, reason);

        const cert = await contract.getCertificate(id);

        expect(cert[6]).to.equal(1n);
        expect(cert[7]).to.equal(reason);

        expect(
          await contract.isValid(id)
        ).to.equal(false);

        accepted++;

      } else {

        await expect(
          contract.connect(certifierA)
            .revokeCertificate(id, reason)
        ).to.be.revertedWith("Invalid reason");

        expect(
          await contract.isValid(id)
        ).to.equal(true);

        rejected++;
      }
    }

    console.log(
      `    Reason fuzz: seed=${SEED + 2}, ` +
      `accepted=${accepted}, rejected=${rejected}`
    );
  });

  // Requirement 3: complete event argument verification.

  it("verifies every issuance event argument for both certifiers", async function () {

    const {
      contract, certifierA, certifierB, producer
    } = await loadFixture(fixture);

    const cases = [
      [certifierA, "E7-EVENT-A"],
      [certifierB, "E7-EVENT-B"]
    ];

    for (const [signer, id] of cases) {

      const tx = await issue(
        contract, signer, producer, id
      );

      const receipt = await tx.wait();

      const event = getEvent(
        contract, receipt, "CertificateIssued"
      );

      const block = await ethers.provider.getBlock(
        receipt.blockNumber
      );

      expect(event).to.not.equal(undefined);

      expect(event.args.certificateId.hash)
        .to.equal(ethers.id(id));

      expect(event.args.certifier)
        .to.equal(signer.address);

      expect(event.args.producer)
        .to.equal(producer.address);

      expect(event.args.ipfsHash)
        .to.equal(CID);

      expect(event.args.carbonIntensity)
        .to.equal(INTENSITY);

      expect(event.args.issuedAt)
        .to.equal(BigInt(block.timestamp));

      const cert = await contract.getCertificate(id);

      expect(cert[5]).to.equal(event.args.issuedAt);
    }
  });

  it("verifies every revocation event argument for certifier and administrator", async function () {

    const {
      contract, admin,
      certifierA, certifierB, producer
    } = await loadFixture(fixture);

    const cases = [
      {
        issuer: certifierA,
        revoker: certifierA,
        id: "E7-REVOKE-EVENT-A",
        reason: "Certifier withdrawal"
      },
      {
        issuer: certifierB,
        revoker: admin,
        id: "E7-REVOKE-EVENT-B",
        reason: "Administrator withdrawal"
      }
    ];

    for (const entry of cases) {

      await issue(
        contract, entry.issuer, producer, entry.id
      );

      const tx = await contract.connect(entry.revoker)
        .revokeCertificate(entry.id, entry.reason);

      const receipt = await tx.wait();

      const event = getEvent(
        contract, receipt, "CertificateRevoked"
      );

      const block = await ethers.provider.getBlock(
        receipt.blockNumber
      );

      expect(event).to.not.equal(undefined);

      expect(event.args.certificateId.hash)
        .to.equal(ethers.id(entry.id));

      expect(event.args.certifier)
        .to.equal(entry.revoker.address);

      expect(event.args.reason)
        .to.equal(entry.reason);

      expect(event.args.revokedAt)
        .to.equal(BigInt(block.timestamp));

      const cert = await contract.getCertificate(
        entry.id
      );

      expect(cert[6]).to.equal(1n);
      expect(cert[7]).to.equal(entry.reason);

      expect(
        await contract.isValid(entry.id)
      ).to.equal(false);
    }
  });
});
