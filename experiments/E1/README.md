# E1 RFNBO research dataset v2 — controlled synthetic experimental baseline

**Status:** Fully reproducible synthetic *research test set*, **not the final empirical ENTSO-E-backed E1 dataset**, and **not legally certified RFNBO eligibility**. This package is a new journal-paper extension; it does not change the original submitted thesis dataset (v1).

## What exists now
- 350 distinct batch-input records, each with explicit UTC production timestamps, commissioning dates, PPA contract volume, bidding zones and asset identity.
- 3,498 UTC hourly load, renewable-generation/allocated-supply, electricity price and illustrative ETS-price records.
- A research rule engine that **computes** additionality, temporal/geographic matching, illustrative GHG saving, Ed25519 evidence integrity, audit completion and prototype yield checks. It does not read any generator-supplied approval label.
- Scenario injection log **kept separately under `evaluation_only/`**, with 28 distinct designed scenarios, thresholds, edge cases and dual-defect cases.
- Reproducible run using seed `20261014`, verified 350/350 agreement against scenario-designed outcomes and 763/763 detected targeted mutations (109 eligible batches × seven dimensions); 12 automated checks pass.
- Synthetic 1 KiB / 4 KiB / 16 KiB JSON evidence files for future E6 contract-storage measurements, with actual bytes and hashes in a manifest.
- Parsed field-level GHG intensity and integer encoding in **milli-gCO₂eq/MJ** (E × 1000), not the old unitless `100 - savings` encoding.

## Required commands (VS Code terminal)

```bash
python -m pip install cryptography
python src/generate_dataset_v2.py --output data_demo --n 350 --seed 20261014
python src/validate_and_report.py --data data_demo
python -m unittest discover -s tests -v
```

The program needs **Python 3.9+** with `cryptography` (standard-library `zoneinfo` is used for the DST case). No blockchain transaction or IPFS node is required for E1 prechecks.

## Folder map

| File | Purpose |
|---|---|
| `src/generate_dataset_v2.py` | Parameterized generator and distinct rule evaluator |
| `src/validate_and_report.py` | Overall/per-rule confusion results and eligible-batch mutation score |
| `data_demo/batches_v2.csv` | Input-only batch attributes; **no decision label** |
| `data_demo/hourly_operations_v2.csv` | Hourly demand, renewable supply and prices, in UTC |
| `data_demo/renewable_installations_v2.csv` | Generation assets and commissioning metadata |
| `data_demo/evaluation_results_v2.csv` | Model predictions, reasons and computed GHG intensities |
| `data_demo/evaluation_only/injection_log_ground_truth.csv` | **Excluded from engine input**; scenario truth |
| `data_demo/evaluation_only/confusion_matrix_per_rule.csv` | Classifications against controlled scenario labels |
| `data_demo/evaluation_only/mutation_test_results.csv` | 763 targeted input mutations and detected failures |
| `data_demo/evidence_sample/*.json` | Actual synthetic byte payloads, 1/4/16 KiB |
| `data_demo/dataset_manifest.json` | Seed, generation mode, source flags, run counts, CSV checksums |
| `documentation/parameter_sources.csv` | Each assumption, unit, provenance and rationale |
| `documentation/requirement_checklist.csv` | E1 implementation evidence and outstanding publication gates |
| `data_empirical_input/entsoe_hourly_profiles_TEMPLATE.csv` | Normalized **external actual data** file schema |

## Eligibility and scope

The generator models **one controlled grid/PPA pathway** rather than claiming every exception allowed by Regulation (EU) 2023/1184. It includes an Article 11 pre-2028 electrolyser exemption until 1 January 2038, 36-month commissioning and aid checks outside the exemption, monthly matching through 2029, hourly matching from 2030, Article 6 low-price exceptions, same bidding zone or interconnected-zone price comparison, and the GHG reference of 94 gCO₂eq/MJ with a 70% saving threshold under 2023/1185. European rules are wider; Article 4 pathways, storage, repowering exceptions, offshore bidding zones, additional-capacity grandfathering and full accredited verification are **not comprehensively modeled**.

The GHG inputs are simulated per Annex-A emissions-component headings, **not an externally validated process life-cycle inventory**. The 22 kg/MWh screening threshold is an additional *prototype operational plausibility condition*, **not an RFNBO legal limit**. Signatures are actually checked using Ed25519, but the *deterministic, publicly reproducible test keys are insecure for real identity/certifier signing*. The audit field is a simulated timestamp, not an accredited audit. Each synthetic batch is allocated an experimental dedicated PPA/renewable installation to avoid overlap in allocated production; the actual industrial asset-sharing question is not tested.

**Synthetic scenario classes are purposefully stratified**; 109/241 is not a representative compliance prevalence estimate. Precision, recall, F1 and 100% scenario-level accuracy are only *internal controlled-test agreement*, not independent industrial/legal eligibility accuracy.

## Essential remaining gate: ENTSO-E data (the supervisor expressly requires this)

The current 3,498 hourly records are **synthetic**. The source of *actual* ENTSO-E historical generation is the Transparency Platform (actual generation per production type, 16.1.B/C); day-ahead prices must be exported from the corresponding market-price dataset. Download both for the chosen four bidding zones and a defined historical **calendar year**, combine them by zone and UTC timestamp, and record **separate URLs/provenance for generation and electricity price**. ENTSO-E exports/API may require registration/token. Do not embed a token in shared scripts.

A normalized empirical CSV must contain:

`zone,technology,timestamp_utc,generation_mw,day_ahead_price_eur_mwh,generation_source_url,price_source_url,source_year`

Use ISO `2025-01-15T14:00:00Z` UTC timestamps; use `Wind Onshore` for the technology field in this prototype. To combine independently normalized exports, use:

```bash
python src/join_entsoe_inputs.py \
  --generation data_empirical_input/actual_generation_normalized.csv \
  --prices data_empirical_input/actual_day_ahead_prices_normalized.csv \
  --output data_empirical_input/entsoe_hourly_profiles.csv
```

The two expected raw-input schemas are supplied as header-only CSV templates in `data_empirical_input/`. They are *normalized exchange schemas*; ENTSO-E's original XML/CSV export formats may require explicit mapping. Do not claim the raw ENTSO-E exports were downloaded for this package.

The profile is a **historical observed shape** normalized to a hypothetical installation capacity in future 2029/2030/2038 scenarios. This is a counterfactual simulation, not actual generation/price in those future years. Deliberately perturbed prices in edge/failure scenarios are marked `CONTROLLED_PRICE_INJECTION`, **not** mislabelled as historical measurements. The code rejects absent or malformed input and cannot silently substitute synthesized generation profiles when an empirical file is supplied.

```bash
python src/generate_dataset_v2.py --output data_empirical --n 350 --seed 20261014 --profile-file data_empirical_input/entsoe_hourly_profiles.csv
python src/validate_and_report.py --data data_empirical
```

**Caution:** empirical replays may expose low-generation hours and real low-price exceptions that invalidate the predesigned scenario expectations. In that case generator stops with an explicit error or reports mismatches. Research-quality completion will require documenting the sampling/conditioning strategy, not silently forcing fake values. The generator's strict source coverage and provenance schema mean this step need not change the output tables, rule-interface design, or test structure.

## Manuscript connection and study boundaries

- **C3:** original 83/85 synthetic-dataset discrepancy and Sepolia event count **remain separate** questions. Do not overwrite v1 or say 109 new eligible batches were on-chain issued.
- **C5/C6/C8:** v2 uses declared gCO₂eq/MJ, measured-formula conversion to integer (×1000) and explicit generative parameter ranges vs observed sample extremes. Existing on-chain values must be explained separately; v2 does not retroactively rewrite them.
- **E1:** controlled test foundation is present, but actual ENTSO-E generation/price sourcing and source-informed parameter justification still require completion and supervisory review.
- **E2/E3:** no new RPC timing, chain receipts, or concurrent load tests are produced by this dataset.
- **E4/E5:** no real network cost or contract gas ablation has been performed.
- **E6:** synthetic size-class evidence is ready for 1/4/16 KiB measurement; real evidence-file distributions and blockchain storage measurements remain open.
- **E7:** cryptographic demo evidence verification is not a contract audit, key-custody solution or Slither result.

## Authoritative sources

- [Regulation (EU) 2023/1184, Arts 4–7 and 11](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32023R1184)
- [European Commission: RFNBO ≥70% GHG savings](https://energy.ec.europa.eu/topics/eus-energy-system/hydrogen/renewable-hydrogen_en)
- [Regulation (EU) 2023/1185, Annex A GHG methodology](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32023R1185)
- [ENTSO-E Actual Generation by Production Type](https://transparencyplatform.zendesk.com/hc/en-us/articles/16648290299284-Actual-Generation-per-Production-Type-16-1-B-C)
- [US DOE Hydrogen Program Record 24005](https://www.hydrogen.energy.gov/docs/hydrogenprogramlibraries/pdfs/24005-clean-hydrogen-production-cost-pem-electrolyzer.pdf)
- [IEA Global Hydrogen Review 2024 – GHG emissions](https://www.iea.org/reports/global-hydrogen-review-2024/ghg-emissions-of-hydrogen-and-its-derivatives)

## External review needed before claiming full regulatory fidelity

Review legal implementation against the **latest consolidated** 2023/1184 and relevant national derogations; verify how contracted electricity is attributed across months and whether the Article 6 electricity-price exception affects your selected pathway. Check GHG scope and system boundary against **all required components** of the Annex A methodology and reviewer expectations. These are specialist regulatory-validation tasks, not claims established by this synthetic experiment.
