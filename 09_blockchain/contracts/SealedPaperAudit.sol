// SPDX-License-Identifier: MIT
pragma solidity 0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";

/// @title Tamper-evident audit record for examination papers.
/// @notice Holds only salted references and digests. Never pass raw content or identifiers.
/// @dev The contract makes no external calls and holds no funds, so there is no
///      reentrancy surface and no ReentrancyGuard.
contract SealedPaperAudit is AccessControl, Pausable {
    bytes32 public constant REGISTRAR_ROLE = keccak256("REGISTRAR_ROLE");
    bytes32 public constant DISTRIBUTOR_ROLE = keccak256("DISTRIBUTOR_ROLE");
    bytes32 public constant SECURITY_ROLE = keccak256("SECURITY_ROLE");
    bytes32 public constant PAUSER_ROLE = keccak256("PAUSER_ROLE");
    uint256 public constant MAX_CLOCK_SKEW = 5 minutes;

    enum FingerprintStatus { None, Assigned, Revoked }
    enum DistributionStatus { None, Dispatched, Delivered, Failed, Revoked }
    enum EventKind {
        None, PaperGenerated, FingerprintAssigned, PaperReleased, PaperDistributed,
        AccessAuthorised, LeakInvestigated, VerificationCompleted
    }

    struct PaperInput {
        bytes32 paperRef;
        bytes32 examRef;
        bytes32 generationRef;
        bytes32 questionBankHash;
        bytes32 blueprintHash;
        bytes32 manifestHash;
        uint64 generatedAt;
    }
    struct Paper {
        bytes32 examRef;
        bytes32 generationRef;
        bytes32 questionBankHash;
        bytes32 blueprintHash;
        bytes32 manifestHash;
        uint64 generatedAt;
        uint64 recordedAt;
    }
    struct Fingerprint {
        bytes32 paperRef;
        bytes32 fingerprintHash;
        bytes32 centreRef;
        uint64 assignedAt;
        FingerprintStatus status;
    }
    struct Distribution {
        bytes32 paperRef;
        bytes32 centreRef;
        bytes32 eventHash;
        uint64 distributedAt;
        DistributionStatus status;
    }
    struct SecurityEvent {
        bytes32 paperRef;
        bytes32 dataHash;
        uint64 occurredAt;
        EventKind kind;
    }

    mapping(bytes32 => Paper) private _papers;
    mapping(bytes32 => Fingerprint) private _fingerprints;
    mapping(bytes32 => Distribution) private _distributions;
    mapping(bytes32 => SecurityEvent) private _events;
    mapping(bytes32 => bool) private _usedGeneration;
    mapping(bytes32 => bool) private _usedFingerprintHash;

    event PaperCommitted(bytes32 indexed paperRef, bytes32 indexed examRef, bytes32 generationRef,
        bytes32 questionBankHash, bytes32 blueprintHash, bytes32 manifestHash, uint64 generatedAt);
    event FingerprintAssigned(bytes32 indexed paperRef, bytes32 indexed fingerprintRef,
        bytes32 fingerprintHash, bytes32 centreRef, uint64 assignedAt);
    event FingerprintStatusChanged(bytes32 indexed paperRef, bytes32 indexed fingerprintRef,
        FingerprintStatus status);
    event DistributionRecorded(bytes32 indexed paperRef, bytes32 indexed distributionRef,
        bytes32 centreRef, bytes32 eventHash, uint64 distributedAt, DistributionStatus status);
    event DistributionStatusChanged(bytes32 indexed paperRef, bytes32 indexed distributionRef,
        DistributionStatus status);
    event SecurityEventRecorded(bytes32 indexed paperRef, bytes32 indexed eventRef,
        EventKind indexed kind, bytes32 dataHash, uint64 occurredAt, address actor);

    error ZeroValue();
    error BadTimestamp();
    error Duplicate(bytes32 ref);
    error UnknownRecord(bytes32 ref);
    error BadStatusTransition();

    constructor(address admin) {
        if (admin == address(0)) revert ZeroValue();
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(PAUSER_ROLE, admin);
    }

    function pause() external onlyRole(PAUSER_ROLE) { _pause(); }
    function unpause() external onlyRole(PAUSER_ROLE) { _unpause(); }

    function commitPaper(PaperInput calldata p) external onlyRole(REGISTRAR_ROLE) whenNotPaused {
        _nonZero(p.paperRef);
        _nonZero(p.examRef);
        _nonZero(p.generationRef);
        _nonZero(p.questionBankHash);
        _nonZero(p.blueprintHash);
        _nonZero(p.manifestHash);
        _validTime(p.generatedAt);
        if (_papers[p.paperRef].recordedAt != 0) revert Duplicate(p.paperRef);
        if (_usedGeneration[p.generationRef]) revert Duplicate(p.generationRef);

        _usedGeneration[p.generationRef] = true;
        _papers[p.paperRef] = Paper(p.examRef, p.generationRef, p.questionBankHash,
            p.blueprintHash, p.manifestHash, p.generatedAt, uint64(block.timestamp));
        emit PaperCommitted(p.paperRef, p.examRef, p.generationRef, p.questionBankHash,
            p.blueprintHash, p.manifestHash, p.generatedAt);
    }

    function assignFingerprint(bytes32 fingerprintRef, bytes32 paperRef, bytes32 fingerprintHash,
        bytes32 centreRef, uint64 assignedAt) external onlyRole(REGISTRAR_ROLE) whenNotPaused
    {
        _nonZero(fingerprintRef);
        _nonZero(fingerprintHash);
        _nonZero(centreRef);
        _validTime(assignedAt);
        _paperExists(paperRef);
        if (_fingerprints[fingerprintRef].status != FingerprintStatus.None) revert Duplicate(fingerprintRef);
        if (_usedFingerprintHash[fingerprintHash]) revert Duplicate(fingerprintHash);

        _usedFingerprintHash[fingerprintHash] = true;
        _fingerprints[fingerprintRef] = Fingerprint(paperRef, fingerprintHash, centreRef,
            assignedAt, FingerprintStatus.Assigned);
        emit FingerprintAssigned(paperRef, fingerprintRef, fingerprintHash, centreRef, assignedAt);
    }

    function revokeFingerprint(bytes32 fingerprintRef) external onlyRole(REGISTRAR_ROLE) whenNotPaused {
        Fingerprint storage f = _fingerprints[fingerprintRef];
        if (f.status == FingerprintStatus.None) revert UnknownRecord(fingerprintRef);
        if (f.status != FingerprintStatus.Assigned) revert BadStatusTransition();
        f.status = FingerprintStatus.Revoked;
        emit FingerprintStatusChanged(f.paperRef, fingerprintRef, f.status);
    }

    function recordDistribution(bytes32 distributionRef, bytes32 paperRef, bytes32 centreRef,
        bytes32 eventHash, uint64 distributedAt, DistributionStatus status)
        external onlyRole(DISTRIBUTOR_ROLE) whenNotPaused
    {
        _nonZero(distributionRef);
        _nonZero(centreRef);
        _nonZero(eventHash);
        _validTime(distributedAt);
        _paperExists(paperRef);
        if (status != DistributionStatus.Dispatched && status != DistributionStatus.Delivered) {
            revert BadStatusTransition();
        }
        if (_distributions[distributionRef].status != DistributionStatus.None) revert Duplicate(distributionRef);

        _distributions[distributionRef] = Distribution(paperRef, centreRef, eventHash, distributedAt, status);
        emit DistributionRecorded(paperRef, distributionRef, centreRef, eventHash, distributedAt, status);
    }

    /// @dev Dispatched -> Delivered | Failed | Revoked; Delivered -> Revoked.
    function updateDistributionStatus(bytes32 distributionRef, DistributionStatus status)
        external onlyRole(DISTRIBUTOR_ROLE) whenNotPaused
    {
        Distribution storage d = _distributions[distributionRef];
        DistributionStatus current = d.status;
        if (current == DistributionStatus.None) revert UnknownRecord(distributionRef);
        bool allowed = (current == DistributionStatus.Dispatched &&
                (status == DistributionStatus.Delivered || status == DistributionStatus.Failed ||
                 status == DistributionStatus.Revoked)) ||
            (current == DistributionStatus.Delivered && status == DistributionStatus.Revoked);
        if (!allowed) revert BadStatusTransition();
        d.status = status;
        emit DistributionStatusChanged(d.paperRef, distributionRef, status);
    }

    function recordSecurityEvent(bytes32 eventRef, bytes32 paperRef, EventKind kind,
        bytes32 dataHash, uint64 occurredAt) external onlyRole(SECURITY_ROLE) whenNotPaused
    {
        _nonZero(eventRef);
        _nonZero(dataHash);
        if (kind == EventKind.None) revert ZeroValue();
        _validTime(occurredAt);
        _paperExists(paperRef);
        if (_events[eventRef].kind != EventKind.None) revert Duplicate(eventRef);

        _events[eventRef] = SecurityEvent(paperRef, dataHash, occurredAt, kind);
        emit SecurityEventRecorded(paperRef, eventRef, kind, dataHash, occurredAt, msg.sender);
    }

    // Getters return an all-zero struct for unknown references.
    function getPaper(bytes32 ref) external view returns (Paper memory) { return _papers[ref]; }
    function getFingerprint(bytes32 ref) external view returns (Fingerprint memory) { return _fingerprints[ref]; }
    function getDistribution(bytes32 ref) external view returns (Distribution memory) { return _distributions[ref]; }
    function getSecurityEvent(bytes32 ref) external view returns (SecurityEvent memory) { return _events[ref]; }

    function _nonZero(bytes32 v) private pure {
        if (v == bytes32(0)) revert ZeroValue();
    }

    function _validTime(uint64 t) private view {
        if (t == 0 || t > block.timestamp + MAX_CLOCK_SKEW) revert BadTimestamp();
    }

    function _paperExists(bytes32 ref) private view {
        if (_papers[ref].recordedAt == 0) revert UnknownRecord(ref);
    }
}
