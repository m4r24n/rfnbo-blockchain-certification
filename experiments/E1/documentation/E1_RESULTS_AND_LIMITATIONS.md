# E1 quantitative evaluation — consolidated research record

**Status:** Working E1 evidence for a defined synthetic grid-PPA scenario model; **not an accredited regulatory compliance assessment**. Supervisor gap analysis: Section 4, E1. Original thesis CSV files remain unchanged.

## 1. Fixed design and data provenance

- Seed: `20261014`; 350 batches; 20 intentionally stratified scenarios.
- Observational input: ENTSO-E 2025 **Germany–Luxembourg (DE-LU)** and **France (FR)** Wind Onshore *aggregate bidding-zone generation* and SDAC day-ahead prices, normalized from downloaded files. Generation is **scaled into hypothetical individual asset output**; hourly electrolyser consumption and PPA allocations are simulated. The generating assets, PPA documents, and metered production are not real.
- Historical 2025 hourly and quarter-hour profiles are replayed to *counterfactual* hydrogen-production years 2029, 2030 and 2038. They are not claimed to be actual measurements in those years.
- The generator excludes hours that are incomplete/nonobserved (DE one hourly gap and FR ten affected hours), with **no interpolation**. It does not globally discard low-wind observations. Scenario sampling is purposive, not a representative sample of European production.
- Price exceptions are screened conservatively across all four 15-minute source prices (with a **hypothetical** ETS allowance of EUR 75/tCO2); this is a simulation policy, not authoritative period-by-period market certification.
- Separate evidence/injection files are not passed to the candidate decision function. A *separately implemented* reference evaluator reconstructs the selected rule decisions from inputs. This is **algorithmic reference checking**, not independent industrial or legal ground truth.
- Role/audit and Ed25519 identity records are simulated. The 22 kg/MWh cap is an additional prototype plausibility rule, not a statutory RFNBO requirement.

## 2. Results from regenerated data

| Controlled evaluation | Value |
|---|---:|
| Batch cases evaluated | 350 |
| Hourly production records | 1,346 |
| Provisional eligible classifications | 105 |
| Provisional rejected classifications | 245 |
| Candidate/reference eligibility disagreements | 0 |
| Scenario-design expectation disagreements | 0 |
| Candidate/reference binary TP / TN / FP / FN | 105 / 245 / 0 / 0 |
| Controlled reference precision / recall / F1 | 1.000 / 1.000 / 1.000 |
| Eligible batches used for mutation trials | 105 |
| Total attempted single-rule mutations | 735 |
| Applicable mutations | 612 |
| Applicable mutations agreeing with reference | 612 |
| Targeted mutation failures actually induced | 607 |
| Applicable mutations correctly leaving rule unchanged | 5 |
| Non-applicable mutations excluded (reason recorded) | 123 |
| Regressions tested (combined original plus E1 final) | 95 passing |

**Interpretation:** All numerical classification scores measure *agreement within this controlled synthetic experiment*. **They are not external regulatory accuracy, independent practitioner validation, or an estimate of prevalence of compliant industrial batches.**

### Per-rule test summary

| Rule (failure is positive case) | Reference failure cases | False positive | False negative |
|---|---:|---:|---:|
| Additionality | 107 | 0 | 0 |
| Temporal | 51 | 0 | 0 |
| Geographic | 17 | 0 | 0 |
| GHG | 34 | 0 | 0 |
| Signature | 17 | 0 | 0 |
| Audit | 17 | 0 | 0 |
| Prototype yield plausibility | 17 | 0 | 0 |

**Boundary coverage:** 36 months exactly vs 37 months, 70.00% vs 69.99% savings, end of Article 11 transitional exemption at 1 January 2038, monthly vs hourly correlation, low-price exception, negative market prices, incomplete source observations, and persistent signature validation after CSV reload. Local-time month calculations use CET/CEST; raw records remain UTC.

## 3. Methodological restrictions / remaining publication risks

1. **Regulatory pathway restriction:** This covers one selected *grid-PPA* pathway under Delegated Regulation (EU) 2023/1184, not all Art. 4 exemptions, storage, repowering, offshore electricity, pre-2030 national early-hourly derogations, or accredited scheme audits. Cross-zone testing is restricted to **DE-LU and FR in simulated post-2030 hours**; a conservative hour-by-hour price condition is enforced. Do not describe the implementation as exhaustive regulatory certification.
2. **Additionality electricity backing:** The tested equivalent generation and allocated quantities are simulated from historical *regional* wind shapes. The experiment verifies accounting consistency of those numbers and unique synthetic asset-hour allocation, **not actual PPA ownership or meter traceability**.
3. **GHG:** The 1185 Annex A formula is calculated on sampled component inputs and a fossil comparator of 94 gCO2eq/MJ. Component amounts are not derived from an independent industrial life-cycle inventory; do **not** state that a complete legally verified LCA was conducted.
4. **Temporal low-price exception:** ETS allowance of EUR 75/tCO2 is an illustrative constant, and 2025 prices are replayed for future scenario years. The four-quarter screening is a documented conservative approximation.
5. **Authenticity:** Ed25519 test keys are deterministic and publicly reproducible. No industrial certified signatory verification is claimed. This E1 research evaluation does not replace the E7 contract security and key-custody study.
6. **Operational integration:** This package contains the revised experiment evaluator and raw data; the prototype's existing FastAPI `/batches/{batch_id}/certify` must be integrated with the selected E1 rule engine before the deployed application can be described as running these updated rules. E1 code evidence is **not** proof of a new deployed contract.
7. **Generator/parameter citations:** Random scenario schedule, nominal electrolyser loads, invented PPA sizes/capacities and component emissions are deliberately controlled hypothetical design parameters. Source-informed physical ranges and the assumption table should be checked by the supervisor before journal submission.

## 4. Exact reproducibility commands

From the `E1_RFNBO_v2` project folder (Python 3.10+, `cryptography` installed):

```bash
python src/run_e1_final_experiment.py --input data_empirical_input --output data_e1_final --n 350 --seed 20261014
python src/e1_evaluate_final.py --data data_e1_final
python -m unittest discover -s tests -v
```

Read `data_e1_final/dataset_manifest.json` for source and generated-file SHA-256 checksums. Do not mix these results with thesis v1 certification/transaction counts.

## 5. Regulatory references

- [Delegated Regulation (EU) 2023/1184, Articles 4–7 and 11; consolidated 10 June 2024](https://eur-lex.europa.eu/legal-content/en/ALL/?uri=CELEX:02023R1184-20240610)
- [Delegated Regulation (EU) 2023/1185, Annex A GHG methodology](https://eur-lex.europa.eu/eli/reg_del/2023/1185/oj/eng)
- [ENTSO-E Transparency Platform](https://transparency.entsoe.eu/)
