# E5 — Controlled Solidity gas-design ablation (LOCAL ONLY)

This package implements the five E5 variants requested in the supervisor's *Gap Analysis*, plus a separately labelled E7 security baseline. It is **not** a replacement for the backend or a Sepolia deployment. Files are only added to the existing `smart_contracts` directory.

## Safety and prerequisites

- Use the existing **working copy** `h2-traceability-e1/smart_contracts`, where the 22 E7 tests passed.
- Required pre-existing files: `contracts/CertificateManager.sol` (original archived contract), `contracts/CertificateManagerE7.sol` (22-test security candidate), package/node_modules with Hardhat 2.29.2, ethers v6 and OpenZeppelin v5.
- Local-only `hardhat.e5.config.cjs`: **no network, wallet key, RPC URL, or deployment configuration**. The benchmark itself additionally refuses any chain ID other than local Hardhat `31337`.
- Do not run `npm ci` again or alter existing contracts.

## Copy and run on Mac (Terminal)

```bash
cd "/Users/marzanulislam/Downloads/Master Technische Logistik/Master Thesis/Scientific Paper/Revise/V2.1/h2-traceability-e1/smart_contracts"
unzip -n "$HOME/Downloads/E5_Gas_Ablation_Package.zip" -d .
npx hardhat test --config hardhat.e5.config.cjs test/CertificateManagerE5.test.js
npx hardhat run --config hardhat.e5.config.cjs scripts/e5_benchmark.cjs
```

For the final benchmark, expect files at `smart_contracts/e5_results/`:

- `e5_gas_raw.csv`: deployment and role-enrollment receipts; ten independent issuance+revocation pairs for each variant.
- `e5_gas_summary.csv`: median, mean, minimum, maximum gas; savings vs original V0 and secure V0E7.
- `e5_manifest.json`: fixed inputs, methodology, assumptions, scope and experiment warnings.

**Please upload `e5_gas_summary.csv`** and the test summary to the conversation to decide which variant is safe to freeze.

## Variant design

| Label | Solidity implementation | Change vs previous step | On-chain retrieval and revocation |
|---|---|---|---|
| V0 | `CertificateManager.sol` | Archived original, unmodified. Inherits Ownable + AccessControl. | Full string records; historical unsafe governance. |
| V0E7 | `CertificateManagerE7.sol` | Secure AccessControl-only reference; includes E7 input controls. **Extra reference, not one of the five specified V0–V4 variants.** | Full string records; issuer or admin can revoke. |
| V1 | `CertificateManagerE5V1` | `bytes32` certificate ID instead of string, secured E7 governance. | Full CID and metadata, but raw certificate ID must be resolved off-chain. |
| V2 | `CertificateManagerE5V2` | V1 + digest instead of full CID string. | Contract sees digest, not original resolvable CID; maintain off-chain mapping/index. |
| V3 | `CertificateManagerE5V3` | V2 + only record hash and 3-state status in storage; full other data in issuance logs. | Requires event indexing; for revocation, caller supplies original metadata and the contract verifies its hash/issuer. Reason appears as event text, not stored. |
| V4 | `CertificateManagerE5V4` | V3 + revocation reason represented by `bytes32` digest in event. | Off-chain archived reason (e.g. IPFS) required and verified by comparing digest; not directly retrievable on-chain. |

V1–V4 are derived from V0E7 to preserve uniform security governance. **Do not interpret V1–V4 savings vs V0 as caused entirely by storage optimisations:** security and validation also change. The `saving_vs_V0E7_percent` column gives the cleaner incremental comparison. V1 and V2 preserve issuer or admin revocation authority. V3 and V4 do so by requiring authenticated *metadata input* and checking a stored commitment, which affects calldata and gas.

## Experimental method

- Same compiler version (0.8.20), optimizer OFF, EVM target determined by local Hardhat environment, same hardware, same chain emulator.
- 10 independent new certificate IDs **per variant**, each with an issuance followed by exactly one revocation; same 59-character CID string, 13,000 milli-gCO2eq/MJ and reason text in all variants. Hashed inputs derive from those same strings using keccak256(UTF8 bytes).
- Record `receipt.gasUsed` for deployment, certifier role-enrollment (reported separately), successful issuance, successful revocation. On-chain state checked after each operation.
- Gas usage is a deterministic computation for a given EVM state/input; the ten trials document stability under fresh storage keys, not stochastic uncertainty. Do not infer confidence intervals for deterministic local gas.
- Compare operation-specific median gas and `% saved = 100 × (1 - variantGas / baselineGas)`.
- Distinguish local E5 gas (this experiment) from 30+ Sepolia transaction *latency* measurements planned for E2.
- Benchmarked V3/V4 preserve original issuer access through a preimage-checked revocation call, but impose extra calldata and event-history requirements. Note these interface differences when interpreting the gas table.
- Do not claim any variant automatically enforces RFNBO rules; E1 evaluation remains an off-chain gate.

## Acceptance before E2

1. All E5 tests pass.
2. Final gas summary includes V0, V0E7 and V1–V4 for deployment, issuance and revocation.
3. Manuscript §5.4 reports gas values, percentage differences, event/history dependence, direct on-chain readability trade-offs and the existence of off-chain CID/reason resolution.
4. Select and freeze one **secure** version; update the E1 backend ABI/integration for that version, verify end-to-end, then collect E2 data. Never treat this package as an automatic deployment.
