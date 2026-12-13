// SPDX-License-Identifier: MIT
pragma solidity ^0.8.20;

contract E6StorageBenchmark {

    mapping(uint256 => bytes) private evidence;

    event EvidenceLogged(bytes payload);

    function storeEvidence(
        bytes calldata payload
    ) external {
        evidence[payload.length] = payload;
    }

    function calldataOnly(
        bytes calldata payload
    ) external {
        // Payload remains in the transaction input.
    }

    function logEvidence(
        bytes calldata payload
    ) external {
        emit EvidenceLogged(payload);
    }
}
