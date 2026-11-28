// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title AuditAnchor, anchors the head of the bank's SHA-256 audit chain
/// @notice Once a head is anchored, nobody (not even the bank) can rewrite the events before it without the
/// mismatch being visible: anyone can recompute the chain (shared/audit_chain.py) and compare with this record.
contract AuditAnchor is AccessControl {
    bytes32 public constant BANK_ROLE = keccak256("BANK_ROLE");

    struct Anchor {
        bytes32 head;
        uint256 length;
        uint64 timestamp;
    }

    Anchor[] private _anchors;

    event Anchored(uint256 indexed index, bytes32 head, uint256 length);

    error ChainShrank();

    constructor(address admin, address bank) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(BANK_ROLE, bank);
    }

    function anchor(bytes32 head, uint256 length) external onlyRole(BANK_ROLE) {
        uint256 n = _anchors.length;
        if (n > 0 && length < _anchors[n - 1].length) revert ChainShrank();
        _anchors.push(Anchor(head, length, uint64(block.timestamp)));
        emit Anchored(n, head, length);
    }

    function count() external view returns (uint256) {
        return _anchors.length;
    }

    function latest() external view returns (Anchor memory) {
        return _anchors[_anchors.length - 1];
    }

    function at(uint256 index) external view returns (Anchor memory) {
        return _anchors[index];
    }
}
