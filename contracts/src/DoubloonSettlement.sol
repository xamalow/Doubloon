// SPDX-License-Identifier: MIT
pragma solidity ^0.8.24;

import {AccessControl} from "@openzeppelin/contracts/access/AccessControl.sol";
import {ReentrancyGuard} from "@openzeppelin/contracts/utils/ReentrancyGuard.sol";
import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {SafeERC20} from "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";

/// @notice EIP-3009 receive function, implemented by Circle's USDC (FiatTokenV2) and by DCNYToken.
interface IERC3009 {
    function receiveWithAuthorization(
        address from, address to, uint256 value, uint256 validAfter, uint256 validBefore, bytes32 nonce,
        uint8 v, bytes32 r, bytes32 s
    ) external;
}

/// @title DoubloonSettlement, one transaction pays every party of a purchase
/// @notice The buyer's agent signs one EIP-3009 authorization for the total, made out to this contract. The bank
/// relayer submits it: the contract pulls the total and splits it between the payees (seller, co-author, network
/// fee, or several sellers of one answer) in the same transaction. Nothing stays in the contract.
contract DoubloonSettlement is AccessControl, ReentrancyGuard {
    using SafeERC20 for IERC20;

    bytes32 public constant RELAYER_ROLE = keccak256("RELAYER_ROLE");
    uint256 public constant MAX_PAYEES = 10;

    event Settled(
        bytes32 indexed offerRef, address indexed from, address indexed token, uint256 total,
        address[] payees, uint256[] amounts
    );

    error NoPayees();
    error TooManyPayees();
    error LengthMismatch();
    error SumMismatch();
    error ZeroPayee();

    constructor(address admin, address relayer) {
        _grantRole(DEFAULT_ADMIN_ROLE, admin);
        _grantRole(RELAYER_ROLE, relayer);
    }

    struct Authorization {
        address from;
        uint256 total;
        uint256 validAfter;
        uint256 validBefore;
        bytes32 nonce;
        uint8 v;
        bytes32 r;
        bytes32 s;
    }

    function settle(
        address token,
        Authorization calldata auth,
        address[] calldata payees,
        uint256[] calldata amounts,
        bytes32 offerRef
    ) external onlyRole(RELAYER_ROLE) nonReentrant {
        uint256 n = payees.length;
        if (n == 0) revert NoPayees();
        if (n > MAX_PAYEES) revert TooManyPayees();
        if (n != amounts.length) revert LengthMismatch();
        uint256 sum;
        for (uint256 i; i < n; ++i) {
            if (payees[i] == address(0)) revert ZeroPayee();
            sum += amounts[i];
        }
        if (sum != auth.total) revert SumMismatch();

        IERC3009(token).receiveWithAuthorization(
            auth.from, address(this), auth.total, auth.validAfter, auth.validBefore, auth.nonce, auth.v, auth.r, auth.s
        );
        for (uint256 i; i < n; ++i) {
            if (amounts[i] > 0) IERC20(token).safeTransfer(payees[i], amounts[i]);
        }
        emit Settled(offerRef, auth.from, token, auth.total, payees, amounts);
    }
}
