// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

import "@openzeppelin/contracts/access/AccessControl.sol";
import "@openzeppelin/contracts/access/Ownable.sol";

contract CertificateManager is AccessControl, Ownable {
    bytes32 public constant CERTIFIER_ROLE = keccak256("CERTIFIER_ROLE");

    enum Status { Issued, Revoked, Expired }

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

    constructor() Ownable(msg.sender) {
        _grantRole(DEFAULT_ADMIN_ROLE, msg.sender);
    }

    modifier onlyCertifier() {
        require(hasRole(CERTIFIER_ROLE, msg.sender), "Not an authorized certifier");
        _;
    }

    function addCertifier(address _certifier) external onlyOwner {
        grantRole(CERTIFIER_ROLE, _certifier);
    }

    function removeCertifier(address _certifier) external onlyOwner {
        revokeRole(CERTIFIER_ROLE, _certifier);
    }

    function issueCertificate(
        string calldata certificateId,
        address producer,
        string calldata ipfsHash,
        uint256 carbonIntensity
    ) external onlyCertifier returns (bool) {
        require(!exists[certificateId], "Certificate already exists");

        Certificate memory cert = Certificate({
            certificateId: certificateId,
            producer: producer,
            certifier: msg.sender,
            ipfsHash: ipfsHash,
            carbonIntensity: carbonIntensity,
            issuedAt: block.timestamp,
            status: Status.Issued,
            revocationReason: ""
        });

        certificates[certificateId] = cert;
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

    function revokeCertificate(
        string calldata certificateId,
        string calldata reason
    ) external onlyCertifier returns (bool) {
        require(exists[certificateId], "Certificate not found");
        Certificate storage cert = certificates[certificateId];
        require(cert.status == Status.Issued, "Certificate not active");

        cert.status = Status.Revoked;
        cert.revocationReason = reason;

        emit CertificateRevoked(certificateId, msg.sender, reason, block.timestamp);
        return true;
    }

    function expireCertificate(string calldata certificateId)
        external
        onlyCertifier
        returns (bool)
    {
        require(exists[certificateId], "Certificate not found");
        Certificate storage cert = certificates[certificateId];
        require(cert.status == Status.Issued, "Certificate not active");

        cert.status = Status.Expired;
        return true;
    }

    function getCertificate(string calldata certificateId)
        external
        view
        returns (
            string memory,
            address,
            address,
            string memory,
            uint256,
            uint256,
            Status,
            string memory
        )
    {
        require(exists[certificateId], "Certificate not found");
        Certificate memory cert = certificates[certificateId];
        return (
            cert.certificateId,
            cert.producer,
            cert.certifier,
            cert.ipfsHash,
            cert.carbonIntensity,
            cert.issuedAt,
            cert.status,
            cert.revocationReason
        );
    }

    function isValid(string calldata certificateId) external view returns (bool) {
        return exists[certificateId] && certificates[certificateId].status == Status.Issued;
    }
}
