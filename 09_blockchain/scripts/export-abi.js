const fs = require("fs");
const path = require("path");
const hre = require("hardhat");

const artifact = hre.artifacts.readArtifactSync("SealedPaperAudit");
const out = path.join(__dirname, "..", "abi", "SealedPaperAudit.json");
fs.writeFileSync(out, JSON.stringify(artifact.abi, null, 2) + "\n");
console.log("ABI written to", out);
