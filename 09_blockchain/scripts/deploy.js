const fs = require("fs");
const path = require("path");
const hre = require("hardhat");

async function main() {
  const { ethers, network } = hre;
  const [deployer] = await ethers.getSigners();
  const operator = ethers.getAddress(process.env.OPERATOR_ADDRESS || deployer.address);
  const confirmations = network.name === "sepolia" ? 3 : 1;

  const contract = await (await ethers.getContractFactory("SealedPaperAudit")).deploy(deployer.address);
  const tx = contract.deploymentTransaction();
  const receipt = await tx.wait(confirmations);
  if (receipt.status !== 1) throw new Error("Deployment reverted");

  for (const name of ["REGISTRAR_ROLE", "DISTRIBUTOR_ROLE", "SECURITY_ROLE"]) {
    const grant = await contract.grantRole(await contract[name](), operator);
    await grant.wait(confirmations);
    console.log(`Granted ${name} to ${operator}`);
  }

  const info = {
    network: network.name,
    chainId: Number((await ethers.provider.getNetwork()).chainId),
    address: await contract.getAddress(),
    deployBlock: receipt.blockNumber,
    deploymentTxHash: tx.hash,
    admin: deployer.address,
    operator,
  };
  const file = path.join(__dirname, "..", "deployments", `${network.name}.json`);
  fs.writeFileSync(file, JSON.stringify(info, null, 2) + "\n");
  console.log(info);
}

main().catch((e) => { console.error(e); process.exitCode = 1; });
