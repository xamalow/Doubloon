// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {Test} from "forge-std/Test.sol";
import {IAccessControl} from "@openzeppelin/contracts/access/IAccessControl.sol";
import {Pausable} from "@openzeppelin/contracts/utils/Pausable.sol";
import {DCNYToken} from "../src/DCNYToken.sol";
import {AgentRegistry} from "../src/AgentRegistry.sol";
import {DoubloonSettlement} from "../src/DoubloonSettlement.sol";
import {AuditAnchor} from "../src/AuditAnchor.sol";

contract DoubloonTest is Test {
    DCNYToken token;
    AgentRegistry registry;
    DoubloonSettlement settlement;
    AuditAnchor anchors;

    address admin = makeAddr("admin");
    address relayer = makeAddr("relayer");
    address seller = makeAddr("seller");
    address author = makeAddr("author");
    address network = makeAddr("network");
    address stranger = makeAddr("stranger");
    uint256 agentKey;
    address agent;

    function setUp() public {
        (agent, agentKey) = makeAddrAndKey("agent");
        token = new DCNYToken(admin, relayer);
        registry = new AgentRegistry(admin, relayer);
        settlement = new DoubloonSettlement(admin, relayer);
        anchors = new AuditAnchor(admin, relayer);
        vm.warp(1_800_000_000);
        vm.prank(relayer);
        token.mint(agent, 100e6);
    }

    // ---------------------------------------------------------------- helpers

    function _sign(bytes32 typehash, address to, uint256 value, bytes32 nonce, uint256 validBefore)
        internal
        view
        returns (uint8 v, bytes32 r, bytes32 s)
    {
        bytes32 structHash = keccak256(abi.encode(typehash, agent, to, value, uint256(0), validBefore, nonce));
        bytes32 digest = keccak256(abi.encodePacked("\x19\x01", token.DOMAIN_SEPARATOR(), structHash));
        return vm.sign(agentKey, digest);
    }

    function _auth(uint256 total, bytes32 nonce) internal view returns (DoubloonSettlement.Authorization memory a) {
        uint256 validBefore = block.timestamp + 300;
        (uint8 v, bytes32 r, bytes32 s) =
            _sign(token.RECEIVE_WITH_AUTHORIZATION_TYPEHASH(), address(settlement), total, nonce, validBefore);
        a = DoubloonSettlement.Authorization(agent, total, 0, validBefore, nonce, v, r, s);
    }

    function _split3() internal view returns (address[] memory payees, uint256[] memory amounts) {
        payees = new address[](3);
        amounts = new uint256[](3);
        (payees[0], payees[1], payees[2]) = (seller, author, network);
        (amounts[0], amounts[1], amounts[2]) = (17e5, 2e5, 1e5); // 1.70 + 0.20 + 0.10 = 2.00
    }

    // ---------------------------------------------------------------- DCNYToken

    function test_token_basics() public view {
        assertEq(token.decimals(), 6);
        assertEq(token.symbol(), "dCNY");
        assertEq(token.balanceOf(agent), 100e6);
    }

    function test_only_minter_mints_and_burns() public {
        vm.expectRevert(abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, stranger, token.MINTER_ROLE()));
        vm.prank(stranger);
        token.mint(stranger, 1);
        vm.prank(relayer);
        token.burn(agent, 10e6);
        assertEq(token.balanceOf(agent), 90e6);
    }

    function test_transfer_with_authorization_once_only() public {
        bytes32 nonce = keccak256("n1");
        uint256 validBefore = block.timestamp + 300;
        (uint8 v, bytes32 r, bytes32 s) = _sign(token.TRANSFER_WITH_AUTHORIZATION_TYPEHASH(), seller, 5e6, nonce, validBefore);
        vm.prank(stranger); // anyone may relay a transferWithAuthorization
        token.transferWithAuthorization(agent, seller, 5e6, 0, validBefore, nonce, v, r, s);
        assertEq(token.balanceOf(seller), 5e6);
        assertTrue(token.authorizationState(agent, nonce));
        vm.expectRevert(DCNYToken.AuthorizationUsedOrCanceled.selector);
        token.transferWithAuthorization(agent, seller, 5e6, 0, validBefore, nonce, v, r, s);
    }

    function test_authorization_rejects_tampering_and_expiry() public {
        bytes32 nonce = keccak256("n2");
        uint256 validBefore = block.timestamp + 300;
        (uint8 v, bytes32 r, bytes32 s) = _sign(token.TRANSFER_WITH_AUTHORIZATION_TYPEHASH(), seller, 5e6, nonce, validBefore);
        vm.expectRevert(DCNYToken.InvalidSignature.selector);
        token.transferWithAuthorization(agent, seller, 6e6, 0, validBefore, nonce, v, r, s); // amount changed
        vm.expectRevert(DCNYToken.InvalidSignature.selector);
        token.transferWithAuthorization(agent, stranger, 5e6, 0, validBefore, nonce, v, r, s); // payee changed
        vm.warp(validBefore);
        vm.expectRevert(DCNYToken.AuthorizationExpired.selector);
        token.transferWithAuthorization(agent, seller, 5e6, 0, validBefore, nonce, v, r, s);
    }

    function test_receive_with_authorization_only_by_payee() public {
        bytes32 nonce = keccak256("n3");
        uint256 validBefore = block.timestamp + 300;
        (uint8 v, bytes32 r, bytes32 s) = _sign(token.RECEIVE_WITH_AUTHORIZATION_TYPEHASH(), seller, 5e6, nonce, validBefore);
        vm.expectRevert(DCNYToken.CallerMustBePayee.selector);
        vm.prank(stranger);
        token.receiveWithAuthorization(agent, seller, 5e6, 0, validBefore, nonce, v, r, s);
        vm.prank(seller);
        token.receiveWithAuthorization(agent, seller, 5e6, 0, validBefore, nonce, v, r, s);
        assertEq(token.balanceOf(seller), 5e6);
    }

    function test_cancel_authorization() public {
        bytes32 nonce = keccak256("n4");
        bytes32 structHash = keccak256(abi.encode(token.CANCEL_AUTHORIZATION_TYPEHASH(), agent, nonce));
        (uint8 v, bytes32 r, bytes32 s) =
            vm.sign(agentKey, keccak256(abi.encodePacked("\x19\x01", token.DOMAIN_SEPARATOR(), structHash)));
        token.cancelAuthorization(agent, nonce, v, r, s);
        uint256 validBefore = block.timestamp + 300;
        (v, r, s) = _sign(token.TRANSFER_WITH_AUTHORIZATION_TYPEHASH(), seller, 1e6, nonce, validBefore);
        vm.expectRevert(DCNYToken.AuthorizationUsedOrCanceled.selector);
        token.transferWithAuthorization(agent, seller, 1e6, 0, validBefore, nonce, v, r, s);
    }

    function test_pause_stops_transfers() public {
        vm.prank(admin);
        token.pause();
        vm.expectRevert(Pausable.EnforcedPause.selector);
        vm.prank(agent);
        token.transfer(seller, 1e6);
        vm.prank(admin);
        token.unpause();
        vm.prank(agent);
        token.transfer(seller, 1e6);
        assertEq(token.balanceOf(seller), 1e6);
    }

    // ---------------------------------------------------------------- AgentRegistry

    function test_registry_lifecycle() public {
        bytes32 key = keccak256("agt_1");
        assertFalse(registry.isActive(key));
        vm.startPrank(relayer);
        registry.register(key, agent, keccak256("owner"), keccak256("mandate1"));
        assertTrue(registry.isActive(key));
        assertEq(registry.walletOf(key), agent);
        vm.expectRevert(AgentRegistry.AlreadyRegistered.selector);
        registry.register(key, agent, keccak256("owner"), keccak256("mandate1"));
        registry.updateMandate(key, keccak256("mandate2"));
        assertEq(registry.agentOf(key).mandateHash, keccak256("mandate2"));
        registry.revoke(key);
        assertFalse(registry.isActive(key));
        vm.expectRevert(AgentRegistry.AgentIsRevoked.selector);
        registry.updateMandate(key, keccak256("mandate3"));
        vm.expectRevert(AgentRegistry.UnknownAgent.selector);
        registry.revoke(keccak256("nobody"));
        vm.expectRevert(AgentRegistry.ZeroWallet.selector);
        registry.register(keccak256("agt_2"), address(0), 0, 0);
        vm.stopPrank();
    }

    function test_registry_only_bank() public {
        vm.expectRevert(abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, stranger, registry.BANK_ROLE()));
        vm.prank(stranger);
        registry.register(keccak256("agt_x"), agent, 0, 0);
    }

    // ---------------------------------------------------------------- DoubloonSettlement

    function test_settlement_splits_in_one_transaction() public {
        (address[] memory payees, uint256[] memory amounts) = _split3();
        DoubloonSettlement.Authorization memory a = _auth(2e6, keccak256("s1"));
        vm.expectEmit(true, true, true, true);
        emit DoubloonSettlement.Settled(keccak256("off_1"), agent, address(token), 2e6, payees, amounts);
        vm.prank(relayer);
        settlement.settle(address(token), a, payees, amounts, keccak256("off_1"));
        assertEq(token.balanceOf(seller), 17e5);
        assertEq(token.balanceOf(author), 2e5);
        assertEq(token.balanceOf(network), 1e5);
        assertEq(token.balanceOf(address(settlement)), 0);
        assertEq(token.balanceOf(agent), 98e6);
    }

    function test_settlement_rejects_bad_splits_and_strangers() public {
        (address[] memory payees, uint256[] memory amounts) = _split3();
        DoubloonSettlement.Authorization memory a = _auth(2e6, keccak256("s2"));
        vm.expectRevert(abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, stranger, settlement.RELAYER_ROLE()));
        vm.prank(stranger);
        settlement.settle(address(token), a, payees, amounts, bytes32(0));

        vm.startPrank(relayer);
        amounts[0] = 18e5; // sum 2.10 != 2.00
        vm.expectRevert(DoubloonSettlement.SumMismatch.selector);
        settlement.settle(address(token), a, payees, amounts, bytes32(0));
        amounts[0] = 17e5;
        payees[1] = address(0);
        vm.expectRevert(DoubloonSettlement.ZeroPayee.selector);
        settlement.settle(address(token), a, payees, amounts, bytes32(0));
        vm.expectRevert(DoubloonSettlement.NoPayees.selector);
        settlement.settle(address(token), a, new address[](0), new uint256[](0), bytes32(0));
        vm.expectRevert(DoubloonSettlement.LengthMismatch.selector);
        settlement.settle(address(token), a, new address[](2), new uint256[](3), bytes32(0));
        vm.expectRevert(DoubloonSettlement.TooManyPayees.selector);
        settlement.settle(address(token), a, new address[](11), new uint256[](11), bytes32(0));
        vm.stopPrank();
    }

    function test_settlement_cannot_reuse_or_inflate_an_authorization() public {
        (address[] memory payees, uint256[] memory amounts) = _split3();
        DoubloonSettlement.Authorization memory a = _auth(2e6, keccak256("s3"));
        vm.startPrank(relayer);
        settlement.settle(address(token), a, payees, amounts, bytes32(0));
        vm.expectRevert(DCNYToken.AuthorizationUsedOrCanceled.selector);
        settlement.settle(address(token), a, payees, amounts, bytes32(0));

        DoubloonSettlement.Authorization memory b = _auth(2e6, keccak256("s4"));
        b.total = 3e6; // the relayer tries to take more than the agent signed
        amounts[0] = 27e5;
        vm.expectRevert(DCNYToken.InvalidSignature.selector);
        settlement.settle(address(token), b, payees, amounts, bytes32(0));
        vm.stopPrank();
    }

    function test_onchain_daily_cap() public {
        (address[] memory payees, uint256[] memory amounts) = _split3();
        vm.expectRevert(abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, stranger, settlement.RELAYER_ROLE()));
        vm.prank(stranger);
        settlement.setDailyCap(agent, address(token), 3e6);

        vm.startPrank(relayer);
        settlement.setDailyCap(agent, address(token), 3e6); // 3.00 per day
        settlement.settle(address(token), _auth(2e6, keccak256("c1")), payees, amounts, bytes32(0));
        assertEq(settlement.spentToday(agent, address(token)), 2e6);
        DoubloonSettlement.Authorization memory second = _auth(2e6, keccak256("c2"));
        vm.expectRevert(abi.encodeWithSelector(DoubloonSettlement.DailyCapExceeded.selector, 2e6, 2e6, 3e6));
        settlement.settle(address(token), second, payees, amounts, bytes32(0));
        vm.warp(block.timestamp + 1 days); // a new day resets the counter
        settlement.settle(address(token), _auth(2e6, keccak256("c3")), payees, amounts, bytes32(0));
        vm.stopPrank();
    }

    // ---------------------------------------------------------------- AuditAnchor

    function test_audit_anchor() public {
        vm.startPrank(relayer);
        anchors.anchor(keccak256("head1"), 10);
        anchors.anchor(keccak256("head2"), 25);
        assertEq(anchors.count(), 2);
        assertEq(anchors.latest().head, keccak256("head2"));
        assertEq(anchors.at(0).length, 10);
        vm.expectRevert(AuditAnchor.ChainShrank.selector);
        anchors.anchor(keccak256("head3"), 5);
        vm.stopPrank();
        vm.expectRevert(abi.encodeWithSelector(IAccessControl.AccessControlUnauthorizedAccount.selector, stranger, anchors.BANK_ROLE()));
        vm.prank(stranger);
        anchors.anchor(keccak256("x"), 30);
    }
}
