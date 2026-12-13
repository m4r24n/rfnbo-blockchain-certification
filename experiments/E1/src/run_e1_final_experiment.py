#!/usr/bin/env python3
"""Deterministic, 350-case E1 experimental replay of observed 2025 DE-LU/FR profiles.

Creates counterfactual 2029/2030/2038 hydrogen batches, NOT physical RFNBO compliance.
Scenario log is separate and never supplied to e1_final_engine.assess().
"""
from __future__ import annotations
import argparse, copy, csv, datetime as dt, hashlib, json, math, random, sys
from collections import Counter,defaultdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import generate_dataset_v2 as g
import e1_final_engine as e

SEED=20261014
SCENARIOS=('valid','low_wind_shortfall','additionality_age','aid','missing_ppa','contract_shortfall',
   'temporal_month_shift','temporal_hour_shift','low_price_hour_exception','cross_zone_pass',
   'cross_zone_fail','ghg_fail','ghg_70_boundary_pass','ghg_70_boundary_fail','audit_open',
   'signature_tampered','yield_fail','age_36_boundary_pass','transition_2038_failure','transition_2029_exempt')
SRC={
  'DE_LU':'https://transparency.entsoe.eu/generation/r2/actualGenerationPerProductionType/show',
  'FR':'https://transparency.entsoe.eu/generation/r2/actualGenerationPerProductionType/show'
}

def load_profiles(folder):
    folder=Path(folder); observed={};quarters=defaultdict(list);peak=defaultdict(float)
    files={'DE_LU':('entsoe_hourly_profiles_DE_LU_2025_unfilled.csv','entsoe_15min_profiles_DE_LU_2025_full_year.csv'),
           'FR':('entsoe_hourly_profiles_FR_2025_full_year_unfilled.csv','entsoe_15min_profiles_FR_2025_full_year_unfilled.csv')}
    hashes={}
    for z,(hf,qf) in files.items():
        for f in (hf,qf):
            p=folder/f
            if not p.is_file(): raise FileNotFoundError(f'{p} is missing; see README')
            hashes[f]=g.sha(p.read_bytes())
        for r in g.read_csv(folder/hf):
            if r['zone']!=z:raise ValueError(f'Wrong zone in {hf}')
            ts=g.utc(r['timestamp_utc'])
            # All series mapped by their actual UTC clock. Both areas must exist and be observed.
            key=ts.strftime('%m-%dT%H:%MZ')
            quality=r.get('generation_data_quality','')
            if quality=='observed' and r['generation_mw'] not in ('','N/A'):
                observed[(z,key)]=(float(r['generation_mw']),float(r['day_ahead_price_eur_mwh']))
                peak[z]=max(peak[z],float(r['generation_mw']))
        for r in g.read_csv(folder/qf):
            ts=g.utc(r['timestamp_utc'])
            if r['zone']!=z:raise ValueError('Quarter hour in unexpected zone')
            k=ts.replace(minute=0,second=0).strftime('%m-%dT%H:%MZ')
            # Keep ordered prices; blank values are not accepted.
            if r['day_ahead_price_eur_mwh'] not in ('','N/A'):
                quarters[(z,k)].append((ts.minute,float(r['day_ahead_price_eur_mwh'])))
    for z in ('DE_LU','FR'):
        if peak[z]<=0:raise ValueError('Empty observed profile')
    prices={k:[v for _,v in sorted(rows)] for k,rows in quarters.items() if len(rows)==4 and set(x for x,_ in rows)=={0,15,30,45}}
    return observed, prices, dict(peak), hashes

def reference(t):
    # Reference 2025 UTC clock; future years are explicitly hypothetical counterfactuals.
    # Avoid leap day in samples.
    return t.strftime('%m-%dT%H:%MZ')

def availability(t,zone,obs,prices):
    k=reference(t)
    if (zone,k) not in obs or (zone,k) not in prices:return False
    return True

def choose(rng,scenario,obs,prices,peak):
    # Sample UTC hours from 2025, not only favourable wind hours. No minimum capacity factor filter.
    # Limited rejection sampling selects purpose-designed test conditions, and is documented.
    span=1 if scenario=='low_price_hour_exception' else 4
    for _ in range(50000):
        day=rng.randint(45,330);hour=rng.randint(0,19)
        ref=dt.datetime(2025,1,1,tzinfo=dt.timezone.utc)+dt.timedelta(days=day,hours=hour)
        start=ref.replace(year=2030 if scenario not in ('temporal_month_shift','transition_2029_exempt') else 2029)
        if scenario=='transition_2038_failure':start=start.replace(year=2038)
        zones=('DE_LU','FR') if scenario.startswith('cross_zone') else (rng.choice(('DE_LU','FR')),)*2
        plant,ren=zones
        prod=[start+dt.timedelta(hours=j) for j in range(span)]
        supply_shift=dt.timedelta(days=35) if scenario=='temporal_month_shift' else (
                     dt.timedelta(hours=1) if scenario in ('temporal_hour_shift','low_price_hour_exception') else dt.timedelta())
        supply=[t+supply_shift for t in prod]
        if not all(availability(t,z,obs,prices) for t,z in [(t,plant) for t in prod]+[(t,ren) for t in supply]+[(t,ren) for t in prod]):continue
        if scenario.startswith('cross_zone'):
            deltas=[obs[(ren,reference(t))][1]-obs[(plant,reference(t))][1] for t in prod]
            if scenario=='cross_zone_pass' and min(deltas)<0:continue
            if scenario=='cross_zone_fail' and min(deltas)>=0:continue
        if scenario=='low_price_hour_exception':
            if not all(p<=20 for p in prices[(plant,reference(prod[0]))]):continue
        if scenario in ('temporal_month_shift','temporal_hour_shift'):
            # Inject a mismatch only when the targeted load hour is NOT covered
            # by the Article 6 low-price exception; otherwise the design label is wrong.
            if all(p<=20 or p<0.36*75 for p in prices[(plant,reference(prod[0]))]):continue
        cf=[obs[(ren,reference(t))][0]/peak[ren] for t in supply]
        if scenario=='low_wind_shortfall' and min(cf)>0.08:continue
        # For all other scenarios allow any observed wind, but require physically plausible
        # max 50 MW wind asset to back positive test loads. Low wind is NOT discarded as missing.
        if scenario!='low_wind_shortfall' and min(cf)<0.045:continue
        return prod,supply,plant,ren,cf
    raise ValueError(f'Cannot select observed profile for scenario {scenario}')

def emit(output, input_dir, count=350, seed=SEED):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    rng=random.Random(seed); out=Path(output);out.mkdir(parents=True,exist_ok=True)
    observed,prices,peak,hashes=load_profiles(input_dir)
    batches=[];hours=[];oracle=[]; results=[];schedule=[]
    for i in range(count):
        scenario=SCENARIOS[i%len(SCENARIOS)]; bid=f'RFNBO-E1-{i+1:04d}'
        prod,supply,plant,ren,cf=choose(rng,scenario,observed,prices,peak)
        span=len(prod);load_mw=round(rng.uniform(0.5,2),3);energy=round(span*load_mw,6)
        # Capacity chosen independently of output class, such that basic pass scenarios
        # have plausible renewable generation. The low-wind failure case retains 2 MW cap.
        cap=2 if scenario=='low_wind_shortfall' else min(50.,round(1.35*load_mw/max(min(cf),0.045),4))
        commissioned=dt.date(prod[0].year-2,4,1)
        ren_date=dt.date(prod[0].year-3,4,1)
        if scenario in ('additionality_age','age_36_boundary_pass'):
            commissioned=dt.date(2028,1,1)
            ren_date=g.month_minus(commissioned,37 if scenario=='additionality_age' else 36)
        if scenario in ('transition_2029_exempt','transition_2038_failure'):
            commissioned=dt.date(2027,3,1);ren_date=dt.date(2019,1,1)
        # synthetic Annex categories—not a complete accredited life-cycle inventory
        ghg={'ei_elastic_gco2eq_mj':7.0,'ei_rigid_gco2eq_mj':2.0,'ei_ex_use_gco2eq_mj':0.0,
            'ep_gco2eq_mj':3.0,'etd_gco2eq_mj':1.0,'eu_gco2eq_mj':0.0,'eccs_gco2eq_mj':0.0}
        if scenario=='ghg_fail':ghg['ep_gco2eq_mj']=32.0
        if scenario=='ghg_70_boundary_pass':ghg['ep_gco2eq_mj']=18.2 # E=28.2
        if scenario=='ghg_70_boundary_fail':ghg['ep_gco2eq_mj']=18.2094
        output_kg=energy*(22.01 if scenario=='yield_fail' else 18.2)
        bidrow={'batch_id':bid,'producer_bidding_zone':plant,'energy_bidding_zone':ren,
            'production_start_utc':g.iso(prod[0]),'production_end_utc':g.iso(prod[-1]+dt.timedelta(hours=1)),
            'electrolyser_commissioning_date':commissioned.isoformat(),'renewable_commissioning_date':ren_date.isoformat(),
            'post_2028_capacity_addition':False,'ppa_signed':scenario!='missing_ppa','renewable_electricity_claimed':True,
            'contracted_ppa_mwh':round(energy*(0.5 if scenario=='contract_shortfall' else 1.1),6),
            'renewable_receives_prohibited_aid':scenario=='aid','early_hourly_opt_in':False,
            'renewable_installation_id':f'RE-E1-{i+1:04d}','ppa_id':f'PPA-E1-{i+1:04d}',
            'asset_capacity_mw':f'{cap:.4f}','energy_input_mwh':f'{energy:.6f}','hydrogen_output_kg':f'{output_kg:.7f}',
            'audit_completed_at_utc':'' if scenario=='audit_open' else g.iso(prod[-1]+dt.timedelta(hours=1,minutes=15)),
            'evaluation_timestamp_utc':g.iso(prod[-1]+dt.timedelta(hours=2)),
            'profile_source':'ENTSOE_2025_REGIONAL_WIND_SHAPE_SCALED_SIMULATION',
            'energy_meter_origin':'SIMULATED_NOT_OBSERVED_PPA',
            'evidence_sha256':g.sha(f'{bid}|{seed}|E1|synthetic'.encode()),
            'signer_public_key_hex':'','signature_hex':'' ,**ghg}
        key=Ed25519PrivateKey.from_private_bytes(hashlib.sha256(f'DEMO_ONLY|{seed}|{bid}'.encode()).digest())
        bidrow['signer_public_key_hex']=key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex()
        bidrow['signature_hex']=key.sign(g.signature_bytes(bidrow)).hex()
        if scenario=='signature_tampered':bidrow['signature_hex']='00'+bidrow['signature_hex'][2:]
        alloc_total=0.
        for t,s,c in zip(prod,supply,cf):
            av=cap*c
            alloc=min(load_mw,av)
            if scenario=='low_wind_shortfall':alloc=min(alloc,0.25*load_mw)
            alloc_total+=alloc
            kplant=reference(t);kren=reference(t);kren_supply=reference(s)
            h={'batch_id':bid,'timestamp_utc':g.iso(t),'renewable_supply_timestamp_utc':g.iso(s),
                'historical_reference_plant_utc':g.iso(t.replace(year=2025)),
                'historical_reference_supply_utc':g.iso(s.replace(year=2025)),
                'electrolyser_load_mwh':f'{load_mw:.6f}','renewable_generation_available_mwh':f'{av:.8f}',
                'allocated_ppa_supply_mwh':f'{alloc:.8f}',
                'plant_day_ahead_price_eur_mwh':obs_val(observed,plant,kplant,1),
                'renewable_day_ahead_price_eur_mwh':obs_val(observed,ren,kren,1),
                'plant_price_quarters_json':json.dumps(prices[(plant,kplant)]),
                'renewable_price_quarters_json':json.dumps(prices[(ren,kren)]),
                'ets_allowance_eur_tco2':75,'data_quality':'observed',
                'generation_source_url':SRC[ren], 'price_source_url':'https://transparency.entsoe.eu/',
                'source_year':2025}
            hours.append(h)
        batches.append(bidrow)
        schedule.append({'batch_id':bid,'scenario':scenario,'profile_source_2025':True,
                         'annual_wind_reference_uses_actual':True,'allocation_is_simulated':True})
        # External scenario log: intended defects, not the classifier's output.
        expected={'additionality_age':'additionality','aid':'additionality','missing_ppa':'additionality',
             'contract_shortfall':'additionality','low_wind_shortfall':'additionality',
             'temporal_month_shift':'temporal','temporal_hour_shift':'temporal',
             'cross_zone_fail':'geographic','ghg_fail':'ghg','ghg_70_boundary_fail':'ghg',
             'audit_open':'audit','signature_tampered':'signature','yield_fail':'yield',
             'transition_2038_failure':'additionality'}
        oracle.append({'batch_id':bid,'scenario':scenario,'intended_primary_failure':expected.get(scenario,''),
                       'intended_eligible':scenario not in expected,
                       'oracle_status':'Scenario-design expectation; subject to independent empirical-data checks'})
    by=defaultdict(list)
    for h in hours:by[h['batch_id']].append(h)
    for b in batches:results.append(e.assess(b,by[b['batch_id']]))
    mismatches=[]
    for o,r in zip(oracle,results):
        # Scenario labels alone are NOT treated as legally validated ground truth.
        if (g.bol(o['intended_eligible']) != r['eligible'] or (o['intended_primary_failure'] and
                o['intended_primary_failure'] not in r['failures'].split(';'))):
            mismatches.append({'batch_id':o['batch_id'],'scenario':o['scenario'],
                'scenario_expected':o['intended_eligible'],'actual_eligible':r['eligible'],
                'actual_failures':r['failures']})
    for name,rows in [('batches_e1.csv',batches),('hourly_operations_e1.csv',hours),
                      ('evaluation_results_e1.csv',results),('scenario_injection_log.csv',oracle),
                      ('scenario_expectation_discrepancies.csv',mismatches)]:
        g.write_csv(out/name,rows,columns=(['batch_id','scenario','scenario_expected','actual_eligible','actual_failures'] if name=='scenario_expectation_discrepancies.csv' else None))
    # Confusion against scenario EXPECTATIONS only; no claim of independent accredited truth.
    tp=tn=fp=fn=0
    for o,r in zip(oracle,results):
        true=g.bol(o['intended_eligible']); pred=r['eligible']
        if true and pred:tp+=1
        elif true:fn+=1
        elif pred:fp+=1
        else:tn+=1
    metric=lambda x,y: round(x/y,6) if y else None
    prec=metric(tp,tp+fp);rec=metric(tp,tp+fn)
    stats={'batches':count,'hourly_records':len(hours),'simulated_passes':sum(x['eligible'] for x in results),
        'simulated_rejections':sum(not x['eligible'] for x in results),'intended_scenario_disagreements':len(mismatches),
        'confusion_against_scenario_expectations':{'tp':tp,'tn':tn,'fp':fp,'fn':fn,'precision':prec,'recall':rec,
            'f1':metric(2*tp,2*tp+fp+fn)},
        'per_rule_failures':dict(Counter(rule for r in results for rule in r['failures'].split(';') if rule)),
        'scope':'Selected PPA/same-zone/two-zone-price pathway; modeled asset output scaled from measured regional ENTSO-E profiles; simulated emissions, ETS and signatures.',
        'NOT':'accredited independent regulatory ground truth, real PPA meter data, full life-cycle calculation',
        'seed':seed,'input_sha256':hashes}
    (out/'e1_results_summary.json').write_text(json.dumps(stats,indent=2),encoding='utf-8')
    (out/'dataset_manifest.json').write_text(json.dumps({'experiment':'E1 empirical replay v3','fixed_seed':seed,
       'counterfactual_production_years':[2029,2030,2038], 'historical_generation_price_year':2025,
       'source_data_quality':'Only source hours marked observed, all 4 price quarters present; no interpolation',
       'zone_count':2,'scenarios':list(SCENARIOS),'input_sha256':hashes,
       'output_sha256':{f.name:g.sha(f.read_bytes()) for f in out.glob('*.csv')}},indent=2),encoding='utf-8')
    return stats

def obs_val(lookup,zone,key,index):return lookup[(zone,key)][index]

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--input',default='data_empirical_input');p.add_argument('--output',default='data_e1_final')
    p.add_argument('--n',type=int,default=350);p.add_argument('--seed',type=int,default=SEED);a=p.parse_args()
    print(json.dumps(emit(a.output,a.input,a.n,a.seed),indent=2))
