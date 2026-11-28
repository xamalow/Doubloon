// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";

/// @title AgentRegistry, on-chain KYA (Know Your Agent) of the Doubloon network
/// @notice The bank records which AI agent belongs to which verified customer, under which mandate, and can
/// revoke it at any time. Anyone (sellers, websites) can check that an agent is active.
/// No personal data on-chain: the owner is a salted hash, the mandate is a hash of its JSON.
contract AgentRegistry is AccessControl {
    bytes32 public constant BANK_ROLE = keccak256("BANK_ROLE");

    struct Agent {
        address wallet;
        bytes32 ownerHash;
        bytes32 mandateHash;
        uint64 registeredAt;
        uint64 revokedAt;
        bool exists;
    }

    mapping(bytes32 => Agent) private _agents;

    event AgentRegistered(bytes32 indexed agentKey, address indexed wallet, bytes32 ownerHash, bytes32 mandateHash);
    event MandateUpdated(bytes32 indexed agentKey, bytes32 mandateHash);
    event AgentRevoked(bytes32 indexed agentKey);

    error AlreadyRegistered();
    error UnknownAgent();
    error AgentIsRevoked();
    error ZeroWallet();

    constructor(address admin, address bank) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(BANK_ROLE, bank);
    }

    function register(bytes32 agentKey, address wallet, bytes32 ownerHash, bytes32 mandateHash)
        external
        onlyRole(BANK_ROLE)
    {
        if (_agents[agentKey].exists) revert AlreadyRegistered();
        if (wallet == address(0)) revert ZeroWallet();
        _agents[agentKey] = Agent(wallet, ownerHash, mandateHash, uint64(block.timestamp), 0, true);
        emit AgentRegistered(agentKey, wallet, ownerHash, mandateHash);
    }

    function updateMandate(bytes32 agentKey, bytes32 mandateHash) external onlyRole(BANK_ROLE) {
        Agent storage agent = _agents[agentKey];
        if (!agent.exists) revert UnknownAgent();
        if (agent.revokedAt != 0) revert AgentIsRevoked();
        agent.mandateHash = mandateHash;
        emit MandateUpdated(agentKey, mandateHash);
    }

    function revoke(bytes32 agentKey) external onlyRole(BANK_ROLE) {
        Agent storage agent = _agents[agentKey];
        if (!agent.exists) revert UnknownAgent();
        if (agent.revokedAt != 0) revert AgentIsRevoked();
        agent.revokedAt = uint64(block.timestamp);
        emit AgentRevoked(agentKey);
    }

    function isActive(bytes32 agentKey) external view returns (bool) {
        Agent storage agent = _agents[agentKey];
        return agent.exists && agent.revokedAt == 0;
    }

    function walletOf(bytes32 agentKey) external view returns (address) {
        return _agents[agentKey].wallet;
    }

    function agentOf(bytes32 agentKey) external view returns (Agent memory) {
        return _agents[agentKey];
    }
}
