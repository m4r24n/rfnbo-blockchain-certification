#!/usr/bin/env python3
"""Read-only 10-case empirical replay of *existing* E1 demo batches.

This is an integration smoke test, NOT the final seeded 350-batch study,
independent classification validation, or verified RFNBO certificate engine.
Run in E1_RFNBO_v2 project root:
  python src/run_two_zone_pilot.py --output data_empirical_pilot

Requires two unfilled ENTSO-E annual hourly CSVs already in data_empirical_input/.
Retains low wind, refuses missing wind, never injects prices, never edits data_demo.
"""
from __future__ import annotations
import argparse, csv, datetime as dt, hashlib, json, sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
import generate_dataset_v2 as eng

FILES = {
    'DE_LU': 'entsoe_hourly_profiles_DE_LU_2025_unfilled.csv',
    'FR': 'entsoe_hourly_profiles_FR_2025_full_year_unfilled.csv',
}
# Ten different scenarios, chosen before observing results; all zone references are DE_LU/FR.
PILOT_IDS = (
    'RFNBO-H2-V2-0001', # valid scenario in synthetic run
    'RFNBO-H2-V2-0002', # additionality age
    'RFNBO-H2-V2-0005', # monthly mismatch
    'RFNBO-H2-V2-0006', # hourly mismatch
    'RFNBO-H2-V2-0009', # cross-border price-fail injection in demo -- removed here
    'RFNBO-H2-V2-0010', # GHG fail
    'RFNBO-H2-V2-0013', # audit incomplete
    'RFNBO-H2-V2-0014', # operational yield fail
    'RFNBO-H2-V2-0017', # 70% GHG boundary
    'RFNBO-H2-V2-0024', # cross-border price-pass injection in demo -- removed here
)

REPLAY_COLUMNS = (
    'zone','technology','timestamp_utc','generation_mw','day_ahead_price_eur_mwh',
    'generation_data_quality','generation_observed_quarters','generation_interpolated_quarters',
    'generation_source_url','price_source_url','source_year'
)


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_hourly(source_dir: Path):
    """Load full 2025 UTC hourly series and fail on duplicates/gaps; retain incomplete hours."""
    by_zone = {}
    stats = {}
    for zone, filename in FILES.items():
        path = source_dir / filename
        rows = eng.read_csv(path)
        if len(rows) != 8760:
            raise ValueError(f'{zone}: expected 8760 annual hourly records, got {len(rows)}')
        if not set(REPLAY_COLUMNS).issubset(rows[0]):
            raise ValueError(f'{zone}: expected ENTSO-E join columns not present')
        observed = {}
        missing = []
        low = 0
        all_ts = []
        for row in rows:
            if row['zone'] != zone or row['technology'] != 'Wind Onshore' or row['source_year'] != '2025':
                raise ValueError(f'Unexpected zone/technology/year for {zone}')
            stamp = eng.iso(eng.utc(row['timestamp_utc']))
            if stamp in observed:raise ValueError(f'{zone}: duplicate {stamp}')
            if not row['day_ahead_price_eur_mwh']:
                raise ValueError(f'{zone}: missing day-ahead price {stamp}')
            if not row['generation_source_url'] or not row['price_source_url']:
                raise ValueError(f'{zone}: missing provenance URLs')
            if row['generation_data_quality']!='observed' or row['generation_mw']=='':
                missing.append(stamp)
            else:
                if float(row['generation_mw']) < 0:raise ValueError('Negative generation')
            observed[stamp]=row
            all_ts.append(eng.utc(stamp))
        all_ts.sort()
        if any((b-a) != dt.timedelta(hours=1) for a,b in zip(all_ts,all_ts[1:])):
            raise ValueError(f'{zone}: UTC hourly timeline has a gap')
        numeric=[float(row['generation_mw']) for row in rows if row['generation_data_quality']=='observed' and row['generation_mw']]
        peak=max(numeric)
        low=sum(x / peak < .10 for x in numeric)
        by_zone[zone] = observed
        stats[zone] = {'source_file': filename,'source_sha256':digest(path),
                       'hours':len(rows),'missing_generation_hours':missing,
                       'observed_generation_hours':len(numeric),
                       'observed_peak_mw':peak,'observed_low_wind_hours_below_10pct_of_peak':low}
    if set(by_zone['DE_LU']) != set(by_zone['FR']):
        raise ValueError('DE_LU and FR do not align across UTC hours')
    return by_zone,stats


def lookup_history(by_zone, zone, counterfactual_time: str):
    future = eng.utc(counterfactual_time)
    # Replay 2025 month/day/hour for 2029,2030 and 2038 scenarios.
    # Day-of-week and meteorology in those years are NOT claimed as observed.
    try:
        hist = future.replace(year=2025)
    except ValueError as exc:
        raise ValueError('Leap-day counterfactual requires an explicit mapping policy') from exc
    key = eng.iso(hist)
    row = by_zone[zone].get(key)
    if row is None:raise ValueError(f'Historical hour not in source: {zone} {key}')
    if row['generation_data_quality'] != 'observed' or row['generation_mw']=='':
        raise ValueError(f'Historical generation missing: {zone} {key}; no interpolation or synthetic fallback')
    return row


def run(root: Path, output: Path):
    inp=root/'data_empirical_input'
    by_zone,stats=read_hourly(inp)
    demo=root/'data_demo'
    batches={r['batch_id']:r for r in eng.read_csv(demo/'batches_v2.csv')}
    orig_hours=defaultdict(list)
    for r in eng.read_csv(demo/'hourly_operations_v2.csv'):
        orig_hours[r['batch_id']].append(r)
    oracle={r['batch_id']:r for r in eng.read_csv(demo/'evaluation_only'/'injection_log_ground_truth.csv')}
    results=[];new_batches=[];new_hours=[];comparison=[];backing_evidence=[]
    for bid in PILOT_IDS:
        b = dict(batches[bid])
        if b['producer_bidding_zone'] not in FILES or b['energy_bidding_zone'] not in FILES:
            raise ValueError(f'Pilot zones were not restricted to the observed areas: {bid}')
        renzone=b['energy_bidding_zone'];prodzone=b['producer_bidding_zone']
        peak=stats[renzone]['observed_peak_mw']
        cap=float(b['asset_capacity_mw']) # from v2 demo, a hypothetical asset capacity
        hs=[]
        for orig in orig_hours[bid]:
            h = dict(orig)
            # Plant price uses production time, but renewable generation must use
            # the *actual recorded supply timestamp*. This matters for intentional
            # month/time-shift scenarios (e.g. RFNBO-H2-V2-0005).
            plant=lookup_history(by_zone,prodzone,h['timestamp_utc'])
            renew=lookup_history(by_zone,renzone,h['renewable_supply_timestamp_utc'])
            cf = float(renew['generation_mw'])/peak
            if cf < 0 or cf > 1.0+1e-9:raise ValueError('Out-of-range capacity-factor proxy')
            available = cap*cf
            h['renewable_generation_available_mwh']=f'{available:.8f}'
            # Preserve only independently controlled temporal supply-failure scenarios.
            # Do NOT retain synthetic scenario price perturbations, or label them observed.
            scen=oracle[bid]['injected_scenario']
            if scen in {'renewable_shortfall','hour_edge_fail','multi_defect'}:
                supply = float(orig['allocated_ppa_supply_mwh'])
            else:
                supply = available
            h['allocated_ppa_supply_mwh']=f'{min(supply,available):.8f}'
            h['plant_day_ahead_price_eur_mwh']=plant['day_ahead_price_eur_mwh']
            h['renewable_day_ahead_price_eur_mwh']=renew['day_ahead_price_eur_mwh']
            h['profile_source']='ENTSOE_2025_HISTORICAL_SHAPE_REPLAY'
            h['price_data_origin']='ENTSOE_2025_HOURLY_MEAN_REPLAY'
            h['generation_reference_source_url']=renew['generation_source_url']
            h['day_ahead_price_reference_source_url']=plant['price_source_url']
            h['generation_reference_year']='2025'
            h['historical_reference_timestamp_utc']=eng.iso(eng.utc(h['renewable_supply_timestamp_utc']).replace(year=2025))
            h['plant_price_reference_timestamp_utc']=eng.iso(eng.utc(h['timestamp_utc']).replace(year=2025))
            hs.append(h)
        b['electricity_source_profile']='ENTSOE_2025_HISTORICAL_SHAPE_REPLAY'
        b['day_ahead_price_data_origin']='ENTSOE_2025_HOURLY_MEAN_REPLAY'
        b['data_profile_mode']='TWO_ZONE_EMPIRICAL_PILOT'
        b['profile_reference_year']='2025'
        b['reference_generation_source_url']=by_zone[renzone][hs[0]['historical_reference_timestamp_utc']]['generation_source_url']
        # Independent *evidence-sufficiency audit*: do not equate the Article 6
        # low-price matching exception with sufficient Article 5 PPA production.
        # This is NOT an RFNBO legal classification: the pilot records only the
        # production-window supply and cannot prove PPA generation across the
        # entire relevant accounting period or exclude cross-batch allocation.
        claimed=float(b['energy_input_mwh'])
        allocated=sum(float(h['allocated_ppa_supply_mwh']) for h in hs)
        window_available=sum(float(h['renewable_generation_available_mwh']) for h in hs)
        supply_keys=[(b['renewable_installation_id'],h['renewable_supply_timestamp_utc']) for h in hs]
        if len(supply_keys)!=len(set(supply_keys)):
            raise ValueError(f'{bid}: duplicate renewable-asset/timestamp allocation within one batch')
        backing_evidence.append({
            'batch_id':bid,
            'claimed_electricity_mwh':f'{claimed:.8f}',
            'contracted_ppa_mwh':b['contracted_ppa_mwh'],
            'renewable_available_at_recorded_supply_hours_mwh':f'{window_available:.8f}',
            'allocated_ppa_supply_in_pilot_mwh':f'{allocated:.8f}',
            'pilot_window_uncovered_claim_mwh':f'{max(0,claimed-allocated):.8f}',
            'pilot_window_backing_status':('NOT_DEMONSTRATED_IN_PILOT_WINDOW'
                if allocated+1e-7<claimed else 'WINDOW_ALLOCATION_COVERS_CLAIM_ONLY'),
            'full_ppa_backing_proven':'False',
            'limitation':'Pilot covers selected operating/supply hours only; full PPA accounting and prior allocations not available.'
        })
        res=eng.evaluate(b,hs)
        res['demo_scenario_name']=oracle[bid]['injected_scenario']
        results.append(res)
        new_batches.append(b);new_hours.extend(hs)
        comparison.append({'batch_id':bid,'scenario':oracle[bid]['injected_scenario'],
             'original_demo_expected_eligible':oracle[bid]['expected_eligible'],
             'empirical_replay_eligible':res['eligible'],
             'empirical_replay_failures':res['failures'],
             'matches_old_scenario_label':eng.bol(oracle[bid]['expected_eligible'])==res['eligible'],
             'note':'Not an accuracy score: observed conditions replace intentionally injected prices/supply.'})
    output.mkdir(parents=True,exist_ok=True)
    eng.write_csv(output/'batches_pilot_inputs.csv',new_batches)
    eng.write_csv(output/'hourly_pilot_inputs.csv',new_hours)
    eng.write_csv(output/'pilot_engine_results.csv',results)
    eng.write_csv(output/'pilot_backing_evidence_audit.csv',backing_evidence)
    eng.write_csv(output/'old_scenarios_vs_empirical_results_NOT_ACCURACY.csv',comparison)
    q={'description':'Read-only 10-batch input-integration pilot; not final E1 experiment',
       'simulated_batch_years':'2029/2030 counterfactual replay of 2025 observed shapes',
       'number_pilot_batches':len(new_batches),'number_hourly_operation_rows':len(new_hours),
       'eligible_under_current_simplified_engine':sum(eng.bol(r['eligible']) for r in results),
       'empirical_source_quality':stats,
       'sampling_note':'Selected 10 prelisted v2 demo IDs. Not a random, representative or independent ground-truth sample.',
       'quality_policy':'Strictly observed 4/4 quarters; no interpolation; fail on any required missing hour; low-wind not discarded.',
       'generation_timestamp_policy':'Reference wind generation to renewable_supply_timestamp_utc, not hydrogen production timestamp.',
       'ppa_backing_audit':'A separate pilot-window allocation audit is reported. Neither low-price temporal matching nor a nominal contracted amount proves effective full-period PPA generation.',
       'wind_scaling':'Observed bidding-zone aggregated wind / observed annual zone peak × hypothetical asset capacity',
       'price_policy':'2025 day-ahead quarter-hour price arithmetic mean for initial hourly engine; native 15-minute prices retained externally',
       'cautions':['Observed zone aggregate ≠ contracted plant electricity or PPA proof.',
                   'Replayed 2025 prices are not observed future prices.',
                   'Current rule engine requires independent legal and LCA fidelity review.',
                   'Old synthetic injection labels are not appropriate oracle for newly observed conditions.']}
    (output/'pilot_quality_report.json').write_text(json.dumps(q,indent=2)+'\n',encoding='utf8')
    print(f'Pilot generated: {len(new_batches)} batches, {len(new_hours)} hourly rows. Simplified engine eligible: {q["eligible_under_current_simplified_engine"]}.')
    print('Output:',output)
    return q


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--output',default='data_empirical_pilot')
    args=p.parse_args()
    run(ROOT, ROOT/args.output)
if __name__=='__main__':main()
