const fs = require("fs");
const path = require("path");
const { expect } = require("chai");
const hre = require("hardhat");
const { loadFixture, time } = require("@nomicfoundation/hardhat-network-helpers");

const { ethers } = hre;
const h = (s) => ethers.id(s);
const Z = ethers.ZeroHash;

async function deploy() {
  const [admin, operator, outsider] = await ethers.getSigners();
  const c = await (await ethers.getContractFactory("SealedPaperAudit")).deploy(admin.address);
  for (const r of ["REGISTRAR_ROLE", "DISTRIBUTOR_ROLE", "SECURITY_ROLE"]) {
    await c.grantRole(await c[r](), operator.address);
  }
  const now = await time.latest();
  const paper = {
    paperRef: h("p"), examRef: h("e"), generationRef: h("g"), questionBankHash: h("q"),
    blueprintHash: h("b"), manifestHash: h("m"), generatedAt: now,
  };
  return { c, op: c.connect(operator), admin, operator, outsider, paper, now };
}

async function committed() {
  const f = await deploy();
  await f.op.commitPaper(f.paper);
  return f;
}

describe("SealedPaperAudit", () => {
  it("deploys with admin and pauser roles only for the admin", async () => {
    const { c, admin } = await loadFixture(deploy);
    expect(await c.hasRole(Z, admin.address)).to.equal(true);
    expect(await c.hasRole(await c.PAUSER_ROLE(), admin.address)).to.equal(true);
    expect(await c.hasRole(await c.REGISTRAR_ROLE(), admin.address)).to.equal(false);
  });

  it("matches the checked-in ABI", async () => {
    const file = path.join(__dirname, "..", "abi", "SealedPaperAudit.json");
    const norm = (abi) => new ethers.Interface(abi).format(false).sort();
    const compiled = hre.artifacts.readArtifactSync("SealedPaperAudit").abi;
    expect(norm(JSON.parse(fs.readFileSync(file)))).to.deep.equal(norm(compiled));
  });

  it("registers a paper commitment and emits an event", async () => {
    const { c, op, paper } = await loadFixture(deploy);
    await expect(op.commitPaper(paper)).to.emit(c, "PaperCommitted");
    expect((await c.getPaper(paper.paperRef)).manifestHash).to.equal(paper.manifestHash);
  });

  it("prevents duplicate paper and generation commitments", async () => {
    const { c, op, paper } = await loadFixture(committed);
    await expect(op.commitPaper(paper)).to.be.revertedWithCustomError(c, "Duplicate");
    await expect(op.commitPaper({ ...paper, paperRef: h("p2") })).to.be.revertedWithCustomError(c, "Duplicate");
  });

  it("rejects invalid input", async () => {
    const { c, op, paper, now } = await loadFixture(deploy);
    await expect(op.commitPaper({ ...paper, manifestHash: Z })).to.be.revertedWithCustomError(c, "ZeroValue");
    await expect(op.commitPaper({ ...paper, generatedAt: now + 3600 })).to.be.revertedWithCustomError(c, "BadTimestamp");
    await expect(op.assignFingerprint(h("f"), h("none"), h("fh"), h("c"), now))
      .to.be.revertedWithCustomError(c, "UnknownRecord");
  });

  it("assigns, deduplicates and revokes fingerprints", async () => {
    const { c, op, paper, now } = await loadFixture(committed);
    await expect(op.assignFingerprint(h("f"), paper.paperRef, h("fh"), h("c"), now))
      .to.emit(c, "FingerprintAssigned");
    await expect(op.assignFingerprint(h("f2"), paper.paperRef, h("fh"), h("c"), now))
      .to.be.revertedWithCustomError(c, "Duplicate");
    await op.revokeFingerprint(h("f"));
    await expect(op.revokeFingerprint(h("f"))).to.be.revertedWithCustomError(c, "BadStatusTransition");
  });

  it("records distribution and enforces status transitions", async () => {
    const { c, op, paper, now } = await loadFixture(committed);
    await expect(op.recordDistribution(h("d"), paper.paperRef, h("c"), h("ev"), now, 1))
      .to.emit(c, "DistributionRecorded");
    await expect(op.updateDistributionStatus(h("d"), 2)).to.emit(c, "DistributionStatusChanged");
    await expect(op.updateDistributionStatus(h("d"), 1)).to.be.revertedWithCustomError(c, "BadStatusTransition");
  });

  it("records each security event kind once", async () => {
    const { c, op, paper, now } = await loadFixture(committed);
    for (let kind = 1; kind <= 7; kind++) {
      await expect(op.recordSecurityEvent(h(`ev${kind}`), paper.paperRef, kind, h("data"), now))
        .to.emit(c, "SecurityEventRecorded");
    }
    await expect(op.recordSecurityEvent(h("ev1"), paper.paperRef, 1, h("data"), now))
      .to.be.revertedWithCustomError(c, "Duplicate");
    const logs = await c.queryFilter(c.filters.SecurityEventRecorded(paper.paperRef));
    expect(logs.length).to.equal(7);
  });

  it("blocks unauthorised callers", async () => {
    const { c, outsider, paper } = await loadFixture(deploy);
    await expect(c.connect(outsider).commitPaper(paper))
      .to.be.revertedWithCustomError(c, "AccessControlUnauthorizedAccount");
    await expect(c.connect(outsider).pause())
      .to.be.revertedWithCustomError(c, "AccessControlUnauthorizedAccount");
  });

  it("halts writes while paused and resumes after", async () => {
    const { c, op, paper } = await loadFixture(deploy);
    await c.pause();
    await expect(op.commitPaper(paper)).to.be.revertedWithCustomError(c, "EnforcedPause");
    await c.unpause();
    await expect(op.commitPaper(paper)).to.emit(c, "PaperCommitted");
  });
});
