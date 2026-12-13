# Rule-gated, blockchain-anchored certification of renewable hydrogen batches

Research prototype: FastAPI backend, React frontend, Ethereum-compatible Solidity contracts, IPFS evidence anchoring and SQLite indexing. This is a technical feasibility demonstrator, not an accredited RFNBO certification service. The E1 generator models selected RFNBO pathways with synthetic batches and historical DE-LU/FR 2025 electricity profiles.

## Repository map
- `backend/`, `frontend/`: application source and dependency manifests.
- `smart_contracts/`: evaluated contract, earlier baseline, ablation/storage variants and tests.
- `experiments/E1/`: seeded generator, rule tests and final synthetic experimental dataset.
- `experiments/E2/` through `experiments/E7/`: available scripts and reported result files. Original collection output is also retained under the application/contract directories where relevant.

Evaluated Sepolia contract: `0x90D2F55ce7090211bF589403cFdaD66CC2735F36` (chain ID 11155111). Source verification is pending.

## Reproduction (draft)
Use the dependency manifests and environment reported in the manuscript. Configure a separate local environment; do not use or distribute the original signing key. Public-chain write experiments spend testnet gas and change chain state; they are not necessary to inspect the recorded results. Review the experiment reports before running any scripts.

The E1 generator expects four processed historical profiles in `experiments/E1/data_empirical_input/`. These are held separately pending data redistribution review. The final generator uses seed 20261014; from `experiments/E1/`, the intended command is:

```bash
python src/run_e1_final_experiment.py --input data_empirical_input --output reproduced_e1 --n 350 --seed 20261014
```

This produces new files without overwriting the archived final dataset. It has not been rerun as part of release preparation. Preserve the final E1 cross-check and mutation results separately from generator outputs.

Original E2–E7 result archives, compressed E3 raw logs, and compiler evidence are retained outside this repository pending review. Final release links and archive DOI will be inserted after deposit. The parallel-write script and complete environment/reproduction instructions require confirmation. Do not publish this draft until credential, data rights, source completeness and co-author approval checks are complete.
