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

## Second run, with the USDC rail (28 November 2026)

| Step | What happened | Transaction |
|---|---|---|
| Agent registered on-chain | New custodial agent wallet `0x9c496dEA1684916d2632Dfbad806e4Bf7AE0C496` | [0xfe33fd73…](https://sepolia.basescan.org/tx/0xfe33fd731f9db00525dcf4936ac5c079b126eff01634bace341bbc7abd470312) |
| Mandate on-chain | Hash of the new mandate written to the AgentRegistry | [0xaa6cf80d…](https://sepolia.basescan.org/tx/0xaa6cf80dd545033056af6122f9784526c2ac0cdeae785e78aae77c9170c6c58f) |
| dCNY top-up | 20 dCNY minted | [0x821cd320…](https://sepolia.basescan.org/tx/0x821cd32036de03ab3574e34849244f05b40bf7a93c68c2b47defae188b44b06b) |
| dCNY purchase, split | 3.06 / 0.36 / 0.18 dCNY in one transaction | [0x9150df6a…](https://sepolia.basescan.org/tx/0x9150df6aa2c96bfdab2412faa1b31b428fa0d781db46ce78464e8fc19bfbadbd) |
| Purchase after approval | Approved in the AI assistant, then settled | [0x1094fc00…](https://sepolia.basescan.org/tx/0x1094fc001946e652ec2e7ac9b9e361615357af11c1cddae1ffe3ba37c7a2d4ea) |
| USDC top-up | 1 USDC from the bank treasury to the agent wallet | [0x1ba62b20…](https://sepolia.basescan.org/tx/0x1ba62b20e9ae2ebc275cd6cf142efb70a173537db3fb979e2f37531c1266b717) |
| USDC purchase, split | 0.425 / 0.05 / 0.025 USDC in one transaction through DoubloonSettlement | [0xc78228e0…](https://sepolia.basescan.org/tx/0xc78228e0268a46814746683bb87fd026f2e0efad2af0b559dec63494d5ebfed0) |
| USDC withdrawal | 0.20 USDC back to the treasury, signed by the custodial key, gas paid by the bank relayer | [0x5ebe6d07…](https://sepolia.basescan.org/tx/0x5ebe6d075b5d414921a79bc24d51802f44c5e6c6fc4fa8c9aebb72bc939bb441) |
| Audit anchored | Head of the audit chain written to AuditAnchor | [0x08d44a50…](https://sepolia.basescan.org/tx/0x08d44a504304d4f5d028b7a365ee9ada253178573370cd428f2bc7e6b1f0bfcc) |

## Demo agent funded (scripts/fund_demo.py)

Li's demo agent `agt_78889759`, wallet `0xa9681A47d630b29D3494064b37AEcE7676E6f169`:
3 USDC from the treasury ([0x96ba2bf5…](https://sepolia.basescan.org/tx/0x96ba2bf5d784088d865115fac96e81e728d8a9b3fbf5b378917a44516595735f)),
50 dCNY minted ([0xd4ee7153…](https://sepolia.basescan.org/tx/0xd4ee71531041325e0fbc3c3ba1564c2c2ac8e2b8341d7927efdf844ead82d0a1)).

Not done yet: a mainnet run (real USDC), which needs the team's explicit go-ahead.

## On-chain daily cap (W3-22)

DoubloonSettlement v2 enforces a daily cap per agent wallet and token, set from the mandate: even a compromised bank
server cannot settle more than the daily budget through the contract. The token and the registry were kept.

| Step | Transaction |
|---|---|
| DoubloonSettlement v2 deployed at [0x7Bb4974B9f2d2a668f257fC1C638731e94dFEeBC](https://sepolia.basescan.org/address/0x7Bb4974B9f2d2a668f257fC1C638731e94dFEeBC) (v1 `0xB7013be884113502ac693a6fA4A860A2B2991F49` above) | [0x80c4cfb2…](https://sepolia.basescan.org/tx/0x80c4cfb24abe58e852a3907cca170a4918d090d118716e5a69f5964d655b7aba) |
| Li's agent capped at 36 dCNY per day | [0xc93f51a1…](https://sepolia.basescan.org/tx/0xc93f51a1b18eb2de6c7fcd5e91a48bcf85ecc78db35499d80a38d1483a20fd60) |
| Li's agent capped at 5 USDC per day | [0x3d93ec9c…](https://sepolia.basescan.org/tx/0x3d93ec9cb489cdd2f6782370380eac378cdeb876b8af3b6e48d9a0c7a83a866c) |
