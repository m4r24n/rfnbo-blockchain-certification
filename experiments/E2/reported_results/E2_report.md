# E2 — Latency and experimental environment

## Scope and measurement protocol

The primary measurement campaign used the frozen CertificateManagerE7 deployment on Ethereum Sepolia (chain ID 11155111, contract `0x90D2F55ce7090211bF589403cFdaD66CC2735F36`). Confirmed write latency was measured from the beginning of transaction submission to receipt retrieval (one inclusion confirmation, not finality). Ten successful issuances and ten successful revocations were recorded in each of three measurement windows. Direct RPC retrieval and verification each had 30 successful observations. The direct write workload used synthetic, unpinned CIDs, not legally certified RFNBO evidence.

HTTP retrieval and public verification were measured against revoked certificates, while direct RPC verification was measured against issued certificates. HTTP measurements include the client-observed request/response duration; direct RPC measurements do not include FastAPI processing. Rule-rejection success denotes an ineligible batch correctly rejected before blockchain submission, not successful certification. IPFS upload tests used 4 KiB synthetic files and local Kubo. Independent local validation, SQLite and IPFS function benchmarks were also collected (30 per component); SQLite used a temporary database. These independent timings must not be summed to represent a measured end-to-end write.

On 4 December 2026, following instrumentation of the backend and replacement of fixed gas limits with estimated gas plus a 25% margin, three additional successful issuance/revocation workflows were measured through FastAPI. IPFS upload is a separate endpoint, so the complete issuance workflow includes upload followed by issuance. Supplementary measurements are descriptive (n=3) and not pooled with the primary n=30 distributions. This smaller supplementary sample is a methodological choice, not a separately approved supervisor requirement.

## Primary statistical results

All values in this table are milliseconds. SD is sample standard deviation; p95 is the empirical 95th percentile using linear interpolation; the confidence interval is the percentile bootstrap interval for the median (10,000 resamples, fixed random seed 42). Observations are resampled individually; the intervals do not capture day-level clustering or generalise to other RPC providers or networks.

| Operation | n | Mean | SD | Median | p95 | Min | Max | Median 95% CI |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Direct issuance | 30 | 14650.570 | 8022.206 | 11208.773 | 31032.238 | 4709.886 | 34907.947 | 10829.133–12661.171 |
| Direct revocation | 30 | 11443.942 | 4636.473 | 10913.910 | 22099.699 | 1612.396 | 25162.843 | 9971.989–11813.587 |
| RPC retrieval | 30 | 394.406 | 407.708 | 129.686 | 1069.227 | 83.076 | 1216.750 | 116.323–434.992 |
| RPC verification | 30 | 395.367 | 404.355 | 125.918 | 1064.670 | 104.070 | 1335.765 | 112.923–401.846 |
| HTTP retrieval | 30 | 333.721 | 122.010 | 285.967 | 593.876 | 225.145 | 716.670 | 266.000–322.243 |
| HTTP IPFS upload | 30 | 36.807 | 12.637 | 32.787 | 60.501 | 27.927 | 86.370 | 30.765–37.469 |
| HTTP verification | 30 | 414.892 | 206.700 | 345.213 | 833.016 | 211.486 | 879.502 | 262.395–411.096 |
| HTTP rule rejection | 30 | 1.484 | 1.300 | 1.175 | 1.827 | 1.014 | 8.257 | 1.114–1.244 |

## Supplementary application workflows

All times below are milliseconds; each row has three observations. No inferential confidence intervals are reported for this small supplementary sample.

| Operation | Trial 1 | Trial 2 | Trial 3 | Median |
|---|---:|---:|---:|---:|
| ipfs upload | 56.186 | 42.245 | 54.597 | 54.597 |
| issuance | 27111.139 | 11495.600 | 11739.117 | 11739.117 |
| upload and issuance workflow | 27168.612 | 11538.953 | 11795.528 | 11795.528 |
| revocation | 11307.162 | 11429.127 | 11284.886 | 11307.162 |

IPFS server-handler durations: 45.288 ms, 38.612 ms, 51.480 ms. The stage chart shows actual contemporaneous write stages, excluding the separate IPFS request. `integrated_stage_breakdown.csv` includes residual handler work and client/server overhead to avoid double counting. `send_to_receipt_ms` is not stacked on top of submission and receipt waiting.

## Manuscript-ready interpretation (adapt to manuscript numbering)

Across three measurement windows, confirmed issuance and revocation exhibited median send-to-receipt latencies of 11.21 s (95% bootstrap CI: 10.83–12.66 s) and 10.91 s (9.97–11.81 s), respectively. The corresponding 95th percentiles were 31.03 and 22.10 s. Direct RPC retrieval and verification exhibited medians of 129.69 and 125.92 ms, whereas HTTP retrieval and verification had medians of 285.97 and 345.21 ms. The latter measurements concern different certificate states and a different measurement window; their differences should not be interpreted as isolated application overhead. Rule rejection and 4 KiB evidence upload had median HTTP durations of 1.18 and 32.79 ms, respectively. Three supplementary instrumented workflows yielded median API issuance and revocation durations of 11.74 and 11.31 s, with median upload-plus-issuance duration of 11.80 s. Receipt waiting was the largest measured component in each of the six supplementary write requests. These findings characterise the research prototype under the specified test environment rather than a production service-level guarantee.

## Failures and gas accounting

The primary write campaign recorded 60 successful transactions and one unsuccessful issuance (600,000 gas used; receipt status 0). The direct RPC campaign recorded 60 successful calls and one block-not-found error. The HTTP campaign recorded 120 successful observations and one HTTP 401 authentication failure during the rule-rejection path. Failed observations are preserved and excluded from successful-operation distributions. No failures were recorded in the local component or supplementary workflow files. The six source files reconcile for all 61 primary transaction hashes, gas values, receipt statuses, blocks, effective gas prices and target contract addresses. Base plus effective priority fee equals effective gas price for each row; transaction fee equals gas used multiplied by effective gas price. This is a consistency audit of supplied records, not a new independent network query.

Primary successful issuance consumed 1,025,094 gas per transaction and revocation 467,961. Supplementary writes consumed 1,025,034 and 468,105 gas respectively, using different inputs; do not pool these gas figures. The primary local E5 V0E7 benchmark reported 239,302 and 81,781 gas respectively. The experiments used different environments and inputs. A network gas-accounting change is a possible contributor, but its exact contribution has not been established here. No new gas optimisation or network attribution experiment is necessary for this E2 package. Do not convert Sepolia ETH fees into euros; E4 addresses cost scenarios separately.

## Environment report

| Item | Recorded configuration |
|---|---|
| CPU / RAM | Apple M1 Pro / 16 GiB |
| Architecture | ARM64 |
| OS | macOS 27.0, build 26A428 (as reported by terminal) |
| Python | 3.14.0 |
| Node.js | 22.21.1 |
| web3.py | 7.14.0 |
| FastAPI / Uvicorn | 0.121.2 / 0.38.0 |
| Kubo | 0.38.2 |
| pandas / NumPy / requests (measurement host) | 3.1.1 / 2.5.5 / 2.32.5 |
| Solidity | 0.8.20 in supplied E7 local configuration; deployed compiler settings not independently checked |
| Primary measurement RPC | PublicNode, per prior project discussion; exact endpoint/plan and any changes by measurement day not verified from supplied CSVs |
| Receipt audit | Original RPC, Tenderly and 1RPC fallback; read-only audit, not latency measurements |
| Day 1 UTC | 2026-11-20 04:11:37–05:08:24 |
| Day 2 UTC | 2026-12-02 21:40:49–22:14:25 |
| Day 3 UTC | 2026-12-03 10:10:25–10:44:50 |
| HTTP/local component measurements | 2026-12-03 UTC; exact observation timestamps in raw files |
| Supplementary API measurements | 2026-12-04 UTC; exact observation timestamps in raw file |

## Deliverables and limitations

- `latency_statistics.csv`: all primary, local and supplementary timing summaries; blank CI for n=3 supplementary rows.
- `figure_latency_boxplots.svg` / `.png`: primary distributions, 300 dpi raster and editable vector. Boxes use quartiles, whiskers 1.5 IQR, circles are outliers, triangles are means.
- `figure_stage_breakdown.svg` / `.png`: six actual instrumented write requests, with separate IPFS handler timings reported above.
- `fee_summary.csv`, `failed_observations.csv`, `integrated_stage_breakdown.csv`: supporting tables.
- `raw/`: six unmodified input files, renamed only to remove upload suffixes.
- `analyze.py`: reproducible analysis; run with Python, pandas, NumPy and matplotlib (modern version supporting boxplot tick_labels).

The raw direct RPC timings are not paired internal RPC timings for the HTTP measurements. The original RPC provider plan and deployed compiler configuration remain unverified; fill these fields from existing deployment/measurement records if available. The primary data collection predates the API instrumentation; the n=3 supplementary campaign addresses the integrated timing requirement descriptively. E2 outputs are assembled, but formal acceptance of this smaller supplementary design is the supervisor's decision. C1, C2 and C7 are addressed by replacement measurements; final closure requires replacing inconsistent legacy manuscript figures. E3, not reciprocal latency, will establish measured throughput.
