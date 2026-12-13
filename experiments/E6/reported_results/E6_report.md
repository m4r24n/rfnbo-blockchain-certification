# E6 — Measured storage comparison
Experiment date: 7 December 2026. Scope: supervisor E6, excluding optional second-node retrieval.

## Method
Nine successful local Hardhat transactions, using a separate minimal benchmark contract, with identical repeated nonzero byte 0xab payloads of 1, 4 and 16 KiB. Storage uses fresh slots, calldata-only performs no persistent write, and the event method emits the payload. Receipt gas is inclusive of transaction overhead. The local E5 hybrid issuance reference is 239302 gas (reused, not separately measured for each size). The Sepolia E2 reference is 1025094 gas. These comparisons are between minimal data publication/storage and complete hybrid issuance, not identical functional alternatives.

## Results
See table10_storage_comparison.csv and gas_vs_size.png/svg. Calldata and event measurements coincide; a calldata floor is a plausible explanation (EIP-7623), but the configured hardfork was not independently audited. Sepolia deployment and 1 KiB storage receipts match the saved submissions and both have status 1. Storage used 3666597 gas at block 12290504, versus local 771137; relative hybrid saving on Sepolia is 72.04%. No independent live audit was performed during package consolidation.

## 100 kB feasibility
Slope from local 4 and 16 KiB measurements: 709.5625 gas/byte. Linear extrapolation gives 72703745 gas for 100 KiB (102400 bytes), or 71000795 gas for 100 decimal kB (100000 bytes). Both exceed the local 60000000 gas block limit. The observed Sepolia block limit at the storage receipt was 199804689; the local 100 KiB estimate is 36.39% of that limit. This comparison does not establish Sepolia transaction feasibility: its measured storage gas differs from local execution, and applicable transaction limits and gas accounting may differ. No actual 100 KiB transaction was submitted.

## Evidence sizes
15 nonempty certificate references, 9 distinct CIDs, all retrieved locally. Original content byte lengths: minimum 186, median 375, maximum 4096. Six duplicate references excluded. Three 4096-byte payloads correspond to E2 API experiments; the remaining records include prototype/test certificates. This is indexed experimental evidence, not an industrial document distribution or a complete historical IPFS upload census. The total database count of 16 is from the earlier terminal diagnostic. Raw file sizes and summary retained in original archive.

## Deliverables and limitations
The original ZIP is preserved unchanged; this final package adds measured Table 10 entries, evidence-size table, chart and report. One transaction per local case and one public storage confirmation. No optional second-node experiment. Manuscript integration remains pending.
