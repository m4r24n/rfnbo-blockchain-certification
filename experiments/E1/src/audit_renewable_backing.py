#!/usr/bin/env python3
"""E1 Milestone 9: independent evidence-sufficiency gate for synthetic RFNBO pilots.

This is an evidence audit, NOT a declaration of compliance with EU 2023/1184.
The historical ENTSO-E shape is not a metered output of an accredited PPA asset.

Run from the E1_RFNBO_v2 project root:
    python src/audit_renewable_backing.py --input data_empirical_pilot_corrected \
        --output data_empirical_pilot_corrected/e1_backing_gate_audit.csv

The output does not overwrite the original engine decisions or the dataset.
"""
from __future__ import annotations

import argparse
import csv
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping

TOL = 1e-6


def _number(value: Any, label: str) -> float:
    try:
        x = float(value)
    except (ValueError, TypeError) as exc:
        raise ValueError(f'{label}: not a number ({value!r})') from exc
    if not math.isfinite(x) or x < 0:
        raise ValueError(f'{label}: must be a finite nonnegative number')
    return x


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline='', encoding='utf-8-sig') as stream:
        return list(csv.DictReader(stream))


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('w', newline='', encoding='utf-8') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else ['batch_id'])
        writer.writeheader()
        writer.writerows(rows)


def _is_true(value: Any) -> bool:
    return value is True or str(value).strip().lower() in ('true', '1', 'yes')


def audit_batch(batch: Mapping[str, Any], hours: list[Mapping[str, Any]], *,
                plant_meter_verified: bool = False,
                all_ppa_periods_complete: bool = False,
                ppa_contract_verified: bool = False,
                allocation_ledger_complete: bool = False) -> dict[str, Any]:
    """Audit what the supplied evidence proves; never silently assume coverage.

    The four evidence flags are ONLY valid when supported by externally inspected
    evidence. Marking them True in a unit test demonstrates program behavior;
    it does not turn historical profile shapes into real plant-meter readings.
    """
    bid = str(batch['batch_id'])
    claimed = _number(batch['energy_input_mwh'], f'{bid}: energy input')
    contracted = _number(batch['contracted_ppa_mwh'], f'{bid}: contracted PPA')
    # Validate reported load separately; roundoff allowed for experiment data.
    load_sum = sum(_number(h['electrolyser_load_mwh'], f'{bid}: hourly load') for h in hours)
    allocated = sum(_number(h['allocated_ppa_supply_mwh'], f'{bid}: allocated supply') for h in hours)
    available = sum(_number(h['renewable_generation_available_mwh'], f'{bid}: available generation') for h in hours)
    issues = []
    if not _is_true(batch['ppa_signed']):issues.append('PPA_NOT_SIGNED')
    if not _is_true(batch['renewable_electricity_claimed']):issues.append('RENEWABLE_CLAIM_NOT_SET')
    if contracted + TOL < claimed:issues.append('CONTRACT_AMOUNT_BELOW_CLAIM')
    if abs(load_sum - claimed) > 1e-4:
        issues.append('OPERATING_LOAD_DIFFERS_FROM_BATCH_CLAIM')
    used = set()
    for h in hours:
        a = _number(h['allocated_ppa_supply_mwh'], f'{bid}: hourly allocation')
        g = _number(h['renewable_generation_available_mwh'], f'{bid}: hourly generation')
        if a > g + TOL:issues.append('ALLOCATION_EXCEEDS_MODELLED_GENERATION')
        key = (str(batch['renewable_installation_id']), str(h['renewable_supply_timestamp_utc']))
        if key in used:issues.append('DUPLICATE_ASSET_HOUR_WITHIN_BATCH')
        used.add(key)
    window_gap = max(0.0, claimed - allocated)
    if window_gap > TOL:issues.append('WINDOW_ALLOCATION_BELOW_CLAIM')
    evidence_ready = all((plant_meter_verified, all_ppa_periods_complete,
                          ppa_contract_verified, allocation_ledger_complete))
    if not evidence_ready:
        issues.append('FULL_PPA_EVIDENCE_NOT_VERIFIED')
    # Pilot is an observational slice, not a complete PPA accounting period.
    # Window shortfall is not automatically a regulatory failure pre-2030.
    if any(x in issues for x in ('ALLOCATION_EXCEEDS_MODELLED_GENERATION',
        'DUPLICATE_ASSET_HOUR_WITHIN_BATCH', 'OPERATING_LOAD_DIFFERS_FROM_BATCH_CLAIM')):
        status = 'INCONSISTENT_INPUTS'
    elif any(x in issues for x in ('PPA_NOT_SIGNED', 'RENEWABLE_CLAIM_NOT_SET',
                                   'CONTRACT_AMOUNT_BELOW_CLAIM')):
        status = 'BASIC_BACKING_CONDITION_FAILED'
    elif not evidence_ready:
        status = 'NOT_DEMONSTRATED_IN_AVAILABLE_EVIDENCE'
    elif window_gap > TOL:
        # Even with a complete claim-level ledger, underallocation is a failure.
        status = 'ALLOCATION_SHORTFALL'
    else:
        status = 'EVIDENCE_ACCOUNTING_CHECK_PASSED'
    return {'batch_id':bid,
       'energy_claim_mwh':round(claimed,8),
       'contracted_ppa_mwh':round(contracted,8),
       'operating_load_sum_mwh':round(load_sum,8),
       'allocated_within_selected_supply_hours_mwh':round(allocated,8),
       'generation_available_selected_hours_mwh':round(available,8),
       'selected_window_uncovered_mwh':round(window_gap,8),
       'selected_window_covers_claim':allocated + TOL >= claimed,
       'evidence_ready_flags_all_verified':evidence_ready,
       'status':status,
       'issue_codes':';'.join(sorted(set(issues))),
       'certification_evidence_gate_pass':status == 'EVIDENCE_ACCOUNTING_CHECK_PASSED',
       'note':'Not a legal RFNBO determination; regional wind shape is not verified plant production.'}


def audit_shared_allocations(batches: list[Mapping[str, Any]],
                             by_id: Mapping[str, list[Mapping[str, Any]]]) -> dict[str, set[str]]:
    """Find double-allocation across batches sharing the same asset and UTC hour.

    Sum of claims must not exceed modelled generation at asset-hour granularity.
    Non-identical modelled generation reports for the same key are inconsistent.
    """
    usage: dict[tuple[str, str], list[tuple[str, float, float]]] = defaultdict(list)
    problems: dict[str, set[str]] = defaultdict(set)
    for b in batches:
        bid, asset = str(b['batch_id']), str(b['renewable_installation_id'])
        for h in by_id[bid]:
            key = (asset, str(h['renewable_supply_timestamp_utc']))
            a = _number(h['allocated_ppa_supply_mwh'], f'{bid}: allocation')
            g = _number(h['renewable_generation_available_mwh'], f'{bid}: generation')
            usage[key].append((bid, a, g))
    for _, entries in usage.items():
        available = [x[2] for x in entries]
        if max(available)-min(available)>TOL:
            for bid,_,_ in entries:problems[bid].add('INCONSISTENT_SHARED_GENERATION')
        if sum(x[1] for x in entries)>min(available)+TOL:
            for bid,_,_ in entries:problems[bid].add('CROSS_BATCH_DOUBLE_ALLOCATION')
    return problems


def report(input_dir: Path, output_file: Path) -> list[dict[str, Any]]:
    batches = _read_csv(input_dir / 'batches_pilot_inputs.csv')
    hours = _read_csv(input_dir / 'hourly_pilot_inputs.csv')
    engine_results = {x['batch_id']:x for x in _read_csv(input_dir/'pilot_engine_results.csv')}
    by_id: dict[str, list[dict[str, str]]] = defaultdict(list)
    for h in hours:by_id[h['batch_id']].append(h)
    shared = audit_shared_allocations(batches,by_id)
    output=[]
    for b in batches:
        bid=b['batch_id']
        result=audit_batch(b,by_id[bid]) # all evidence flags remain False for this pilot
        existing=engine_results[bid]
        other=shared.get(bid,set())
        if other:
            result['status']='CROSS_BATCH_ALLOCATION_INCONSISTENCY'
            result['issue_codes']=';'.join(sorted(set(result['issue_codes'].split(';'))|other))
            result['certification_evidence_gate_pass']=False
        result['simplified_engine_eligible']=_is_true(existing['eligible'])
        result['new_gate_status']='ENGINE_REJECTED' if not result['simplified_engine_eligible'] else (
            'PROVISIONAL_ENGINE_PASS_EVIDENCE_INCOMPLETE' if not result['certification_evidence_gate_pass']
            else 'EVIDENCE_GATE_PASSED_NOT_LEGAL_CERTIFICATION')
        output.append(result)
    _write_csv(output_file,output)
    print(f'Audited {len(output)} batches, preserving original engine classifications.')
    print('Provisional engine passes with incomplete independent evidence:',
          sum(r['new_gate_status']=='PROVISIONAL_ENGINE_PASS_EVIDENCE_INCOMPLETE' for r in output))
    print('Output:',output_file)
    return output


def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument('--input',default='data_empirical_pilot_corrected')
    parser.add_argument('--output',default='data_empirical_pilot_corrected/e1_backing_gate_audit.csv')
    args=parser.parse_args()
    report(Path(args.input),Path(args.output))


if __name__=='__main__':main()
