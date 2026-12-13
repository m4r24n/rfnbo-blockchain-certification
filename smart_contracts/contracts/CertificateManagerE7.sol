// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "@openzeppelin/contracts/access/AccessControl.sol";

/// @notice Research prototype: AccessControl-only certificate management.
/// @dev RFNBO rule decisions remain enforced by the off-chain E1 application.
///      This contract does NOT independently verify additionality, temporal,
///      geographical, renewable backing, or signature evidence.
///      Carbon intensity uses milli-gCO2eq/MJ (gCO2eq/MJ * 1000).
contract CertificateManagerE7 is AccessControl {
    bytes32 public constant CERTIFIER_ROLE = keccak256("CERTIFIER_ROLE");
    uint256 public constant MAX_CARBON_INTENSITY_MILLI = 28_200;
    uint256 public constant MAX_ID_BYTES = 128;
    uint256 public constant MAX_CID_BYTES = 128;
    uint256 public constant MAX_REASON_BYTES = 256;

    enum Status { Issued, Revoked }

    struct Certificate {
        string certificateId;
        address producer;
        address certifier;
        string ipfsHash;
        uint256 carbonIntensity;
        uint256 issuedAt;
        Status status;
        string revocationReason;
    }

    mapping(string => Certificate) private certificates;
    mapping(string => bool) private exists;

    event CertificateIssued(
        string indexed certificateId,
        address indexed certifier,
        address indexed producer,
        string ipfsHash,
        uint256 carbonIntensity,
        uint256 issuedAt
    );

    event CertificateRevoked(
        string indexed certificateId,
        address indexed certifier,
        string reason,
        uint256 revokedAt
    );

    constructor(address administrator) {
        require(administrator != address(0), "Zero administrator");
        _grantRole(DEFAULT_ADMIN_ROLE, administrator);
    }

    /// @notice Both helpers and inherited grantRole/revokeRole use the
    ///         same DEFAULT_ADMIN_ROLE authority model; no Ownable bypass.
    function addCertifier(address account) external onlyRole(DEFAULT_ADMIN_ROLE) {
        require(account != address(0), "Zero certifier");
        _grantRole(CERTIFIER_ROLE, account);
    }

    function removeCertifier(address account) external onlyRole(DEFAULT_ADMIN_ROLE) {
        _revokeRole(CERTIFIER_ROLE, account);
    }

    function issueCertificate(
        string calldata certificateId,
        address producer,
        string calldata ipfsHash,
        uint256 carbonIntensity
    ) external onlyRole(CERTIFIER_ROLE) returns (bool) {
        require(bytes(certificateId).length > 0 && bytes(certificateId).length <= MAX_ID_BYTES, "Invalid ID");
        require(!exists[certificateId], "Certificate already exists");
        require(producer != address(0), "Zero producer");
        require(bytes(ipfsHash).length > 0 && bytes(ipfsHash).length <= MAX_CID_BYTES, "Invalid CID");
        require(carbonIntensity <= MAX_CARBON_INTENSITY_MILLI, "Carbon intensity out of range");

        certificates[certificateId] = Certificate({
            certificateId: certificateId,
            producer: producer,
            certifier: msg.sender,
            ipfsHash: ipfsHash,
            carbonIntensity: carbonIntensity,
            issuedAt: block.timestamp,
            status: Status.Issued,
            revocationReason: ""
        });
        exists[certificateId] = true;

        emit CertificateIssued(
            certificateId,
            msg.sender,
            producer,
            ipfsHash,
            carbonIntensity,
            block.timestamp
        );
        return true;
    }

    function revokeCertificate(string calldata certificateId, string calldata reason)
        external
        returns (bool)
    {
        bool admin = hasRole(DEFAULT_ADMIN_ROLE, msg.sender);
        require(admin || hasRole(CERTIFIER_ROLE, msg.sender), "Not authorized to revoke");
        require(exists[certificateId], "Certificate not found");
        Certificate storage cert = certificates[certificateId];
        require(admin || cert.certifier == msg.sender, "Not issuing certifier");
        require(cert.status == Status.Issued, "Certificate not active");
        require(bytes(reason).length > 0 && bytes(reason).length <= MAX_REASON_BYTES, "Invalid reason");

        cert.status = Status.Revoked;
        cert.revocationReason = reason;
        emit CertificateRevoked(certificateId, msg.sender, reason, block.timestamp);
        return true;
    }

    function getCertificate(string calldata certificateId)
        external
        view
        returns (string memory, address, address, string memory, uint256, uint256, Status, string memory)
    {
        require(exists[certificateId], "Certificate not found");
        Certificate memory cert = certificates[certificateId];
        return (
            cert.certificateId, cert.producer, cert.certifier, cert.ipfsHash,
            cert.carbonIntensity, cert.issuedAt, cert.status, cert.revocationReason
        );
    }

    function isValid(string calldata certificateId) external view returns (bool) {
        return exists[certificateId] && certificates[certificateId].status == Status.Issued;
    }
}
