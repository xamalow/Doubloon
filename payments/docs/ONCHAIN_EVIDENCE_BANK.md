# On-chain evidence: the bank layer (Base Sepolia)

Real transactions of the Partner Bank (simulated institution, real infrastructure), produced by
`bank/e2e_base_sepolia.py` on 28 November 2026. Test tokens only (test ETH, test USDC, our dCNY test token).
Payments of the original x402 flow are listed in [ONCHAIN_EVIDENCE.md](ONCHAIN_EVIDENCE.md).

## Contracts (deployed by the bank admin `0x973B953f59E6105b9e72c26563f75B0B6dD4C66d`)

| Contract | Address | Deployment |
|---|---|---|
| DCNYToken (e-CNY-style test token, EIP-3009) | [0x566169162A4152C44DCc4e7b9bcC4F2956B3b9b7](https://sepolia.basescan.org/address/0x566169162A4152C44DCc4e7b9bcC4F2956B3b9b7) | [tx](https://sepolia.basescan.org/tx/0xea2844eabce77d944bd1e087d7ac868baa15ff604064c736ea20256923428b1b) |
| AgentRegistry (on-chain KYA) | [0xbA13546Db9f551D5F53dc7D62B296b4d518A59c0](https://sepolia.basescan.org/address/0xbA13546Db9f551D5F53dc7D62B296b4d518A59c0) | [tx](https://sepolia.basescan.org/tx/0xec39ba29be8955e2eed366ee9bf443eae7f27adeea0786705328e02faa347fd7) |
| DoubloonSettlement (one payment, several payees) | [0xB7013be884113502ac693a6fA4A860A2B2991F49](https://sepolia.basescan.org/address/0xB7013be884113502ac693a6fA4A860A2B2991F49) | [tx](https://sepolia.basescan.org/tx/0xfed2d4edc5c5dfa75a3f9e8abd1611b2aa18ec8f0e142badc006100b92493611) |
| AuditAnchor | [0x5c9d4E1083b370Db51eE695F482c4A816D5BaEee](https://sepolia.basescan.org/address/0x5c9d4E1083b370Db51eE695F482c4A816D5BaEee) | [tx](https://sepolia.basescan.org/tx/0x77b75d0e916273b77fb1ece4d5357ff099e01e381cdbbe4391d632fe0e37e8ec) |

Operating roles (mint, registry writes, settlement, anchoring) belong to the bank relayer
`0x9e9D8989f4449720b08fb836f60345A66Ee23d4D`, which pays the gas: agent wallets never hold ETH.

## Bank flow, 28 November 2026

| Step | What happened | Transaction |
|---|---|---|
| Agent registered on-chain | A verified customer's AI agent gets a custodial wallet (`0x1D46596a75205877b2865b9739D8e88B40004c3F`) and is recorded in the AgentRegistry | [0x3c549933…](https://sepolia.basescan.org/tx/0x3c5499338a93c2c352ff4f003b8361d754e22b9516c6a976f62c9dcb5685b1dc) |
| Top-up | 20 dCNY minted to the agent wallet (deposit tokenised) | [0x5d7b7e48…](https://sepolia.basescan.org/tx/0x5d7b7e48c2b374aa6328466e3b5e2e7ef7c05148c6109efb3fa9b7a1a7b0b320) |
| Purchase, split in one transaction | 0.50 USDC-equivalent = 3.60 dCNY: seller 3.06, author 0.36, network fee 0.18, settled before delivery | [0xdba094f2…](https://sepolia.basescan.org/tx/0xdba094f2b8bf801e37cbdc94f189cff2f4bef73a7dcdca93212d7d8cd95c7be1) |
| Purchase after approval | 2.00 USDC-equivalent above the 1.00 threshold: approved by the owner in the AI assistant, then settled | [0x01ffeaf0…](https://sepolia.basescan.org/tx/0x01ffeaf0b6819ca1e203db086502cafd12744dfd8330985a6969fdbd5ff7fb01) |
| Audit anchored | Head of the SHA-256 audit chain written to AuditAnchor | [0x73ae1a60…](https://sepolia.basescan.org/tx/0x73ae1a6068baade84dadc34a6564f69f7ca3c21f6eaa6f919a84f2d5dc8e4ffc) |

Rerun: `.venv/bin/python bank/e2e_base_sepolia.py` (needs the bank wallets of `scripts/create_bank_wallets.py`, a
little test ETH on the relayer, and the deployed contracts).
