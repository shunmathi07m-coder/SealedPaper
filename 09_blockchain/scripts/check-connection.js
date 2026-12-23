const { ethers, network } = require("hardhat");

async function main() {
  const { chainId } = await ethers.provider.getNetwork();
  const [signer] = await ethers.getSigners();
  console.log({
    network: network.name,
    chainId: Number(chainId),
    latestBlock: await ethers.provider.getBlockNumber(),
    signer: signer.address,
    balanceEth: ethers.formatEther(await ethers.provider.getBalance(signer.address)),
  });
}

main().catch((e) => { console.error(e); process.exitCode = 1; });
