// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Script, console} from "forge-std/Script.sol";
import {DoubloonSettlement} from "../src/DoubloonSettlement.sol";

/// Redeploys only DoubloonSettlement (new version), keeping the token, the registry and their state.
contract DeploySettlement is Script {
    function run() external {
        address relayer = vm.envAddress("BANK_RELAYER_ADDRESS");
        vm.startBroadcast();
        DoubloonSettlement settlement = new DoubloonSettlement(msg.sender, relayer);
        vm.stopBroadcast();
        console.log("DoubloonSettlement", address(settlement));
    }
}
