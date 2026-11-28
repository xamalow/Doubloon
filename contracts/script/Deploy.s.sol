// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {DCNYToken} from "../src/DCNYToken.sol";
import {AgentRegistry} from "../src/AgentRegistry.sol";
import {DoubloonSettlement} from "../src/DoubloonSettlement.sol";
import {AuditAnchor} from "../src/AuditAnchor.sol";

/// Deploys the four contracts with the bank admin key; the relayer gets the operating roles.
///
///   BANK_RELAYER_ADDRESS=0x... forge script script/Deploy.s.sol --rpc-url $RPC_URL --broadcast \
///       --private-key <admin key, never committed>
///
/// scripts/deploy_contracts.py wraps this: it loads the admin key from its keystore, passes it on the command
/// line of this process only, and writes deployments/base-sepolia.json from the broadcast receipts.
contract Deploy is Script {
    function run() external {
        address relayer = vm.envAddress("BANK_RELAYER_ADDRESS");
        vm.startBroadcast();
        address admin = msg.sender;
        DCNYToken token = new DCNYToken(admin, relayer);
        AgentRegistry registry = new AgentRegistry(admin, relayer);
        DoubloonSettlement settlement = new DoubloonSettlement(admin, relayer);
        AuditAnchor anchor = new AuditAnchor(admin, relayer);
        vm.stopBroadcast();
        console.log("DCNYToken", address(token));
        console.log("AgentRegistry", address(registry));
        console.log("DoubloonSettlement", address(settlement));
        console.log("AuditAnchor", address(anchor));
    }
}
