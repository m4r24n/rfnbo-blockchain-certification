const hre = require("hardhat");

async function main() {
  const CertificateManager = await hre.ethers.getContractFactory("CertificateManager");
  const contract = await CertificateManager.deploy();

  await contract.waitForDeployment();

  console.log("CertificateManager deployed to:", await contract.getAddress());
}

main().catch((error) => {
  console.error(error);
  process.exit(1);
});

