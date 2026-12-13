#!/usr/bin/env python3
"""Reproducible RFNBO-style synthetic experiment (E1), not a legal certification engine.
Run: python src/generate_dataset_v2.py --output data_demo --seed 20261014 --n 350
Optional empirical generation shapes:
 python src/generate_dataset_v2.py --output data_empirical --profile-file data_empirical_input/entsoe_hourly_profiles.csv --seed 20261014 --n 350

Empirical file columns: zone,technology,timestamp_utc,generation_mw,day_ahead_price_eur_mwh,generation_source_url,price_source_url,source_year
Records must cover simulated month/day/hour lookups, mapped by month/day/hour UTC. No silent fallback.
"""
from __future__ import annotations
import argparse, calendar, csv, datetime as dt, hashlib, json, math, random, statistics
from collections import Counter, defaultdict
from pathlib import Path

SEED=20261014
EF=94.0 # g CO2eq/MJ fossil comparator
LHV=120.0 # MJ/kg for illustrative hydrogen LHV; not used to fabricate regulatory GHG savings
TECH='Wind Onshore'
ZONES=('DE_LU','FR','NL','BE')
CONNECTIONS={frozenset(x) for x in [('DE_LU','FR'),('DE_LU','NL'),('DE_LU','BE'),('FR','BE'),('NL','BE')]}
SCENARIOS=('valid','additionality_age','additionality_aid','missing_ppa','temporal_monthly','temporal_hourly',
           'renewable_shortfall','geographic_unconnected','geographic_price','ghg_fail','signature_missing',
           'signature_tampered','audit_open','yield_fail','low_price_exception','transitional_exemption',
           'boundary_ghg_pass','boundary_ghg_fail','boundary_yield_pass','boundary_yield_fail',
           'boundary_age_pass','boundary_age_fail','multi_defect','geographic_cross_zone_pass',
           'month_edge_pass','hour_edge_fail','dst_utc_boundary','additionality_exemption_expired')
RULES=('additionality','temporal','geographic','ghg','signature','audit','yield')
# Scenario labels are experiment design only. They are NOT passed to the rule engine.
FAIL_EXPECTED={'additionality_age':'additionality','additionality_aid':'additionality','missing_ppa':'additionality',
 'temporal_monthly':'temporal','temporal_hourly':'temporal','renewable_shortfall':'temporal',
 'geographic_unconnected':'geographic','geographic_price':'geographic','ghg_fail':'ghg',
 'signature_missing':'signature','signature_tampered':'signature','audit_open':'audit','yield_fail':'yield',
 'boundary_ghg_fail':'ghg','boundary_yield_fail':'yield','boundary_age_fail':'additionality',
 'hour_edge_fail':'temporal','additionality_exemption_expired':'additionality'}
PUBLIC_REG_1184='https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32023R1184'
PUBLIC_REG_1185='https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32023R1185'

def write_csv(path,rows,columns=None):
    path.parent.mkdir(parents=True,exist_ok=True)
    if columns is None:
        columns=list(rows[0]) if rows else []
    with path.open('w',newline='',encoding='utf-8') as f:
        wr=csv.DictWriter(f,fieldnames=columns,extrasaction='ignore'); wr.writeheader(); wr.writerows(rows)

def read_csv(path):
    with Path(path).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))

def utc(s):return dt.datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(dt.timezone.utc)
def iso(t):return t.astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
def bol(v):return v is True or str(v).strip().lower() in ('true','1','yes')
def month_minus(d,months):
    ix=d.year*12+d.month-1-months
    y,m=divmod(ix,12);m+=1
    return dt.date(y,m,min(d.day,calendar.monthrange(y,m)[1]))

def signature_bytes(data):
    return json.dumps({'batch_id':data['batch_id'],'energy_input_mwh':data['energy_input_mwh'],
      'hydrogen_output_kg':data['hydrogen_output_kg'],'evidence_sha256':data['evidence_sha256']},
      sort_keys=True,separators=(',',':')).encode()

def sha(data):return hashlib.sha256(data).hexdigest()

def verify_signature(b):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    if not b['signature_hex'] or not b['signer_public_key_hex']:return False
    try:
        pub=Ed25519PublicKey.from_public_bytes(bytes.fromhex(b['signer_public_key_hex']))
        pub.verify(bytes.fromhex(b['signature_hex']),signature_bytes(b)); return True
    except Exception:return False

def additionality(b):
    """Selected grid PPA pathway only. Does not model every Article 4 exemption or aid derogation."""
    if not bol(b['ppa_signed']) or not bol(b['renewable_electricity_claimed']):return False
    if float(b['contracted_ppa_mwh'])+1e-9<float(b['energy_input_mwh']):return False
    fuel_date=dt.date.fromisoformat(b['electrolyser_commissioning_date'])
    renewable_date=dt.date.fromisoformat(b['renewable_commissioning_date'])
    produced=utc(b['production_start_utc']).date()
    if fuel_date>produced or renewable_date>produced:return False
    # Art. 11: pre-2028 electrolyser receives Art. 5(a,b) exemption through 2037 (not 2038).
    exempt=(fuel_date<dt.date(2028,1,1) and produced<dt.date(2038,1,1)
            and not bol(b['post_2028_capacity_addition']))
    if exempt:return True
    if renewable_date<month_minus(fuel_date,36):return False
    if bol(b['renewable_receives_prohibited_aid']):return False
    return True

def temporal(b,series):
    if not series:return False
    hourly=utc(b['production_start_utc']).year>=2030 or bol(b['early_hourly_opt_in'])
    # Compare electricity demand with *actual recorded production time* of PPA supply.
    # Note: simplified batch-exclusive renewable allocation, not a full chain-of-custody ledger.
    demand=defaultdict(float); supply=defaultdict(float)
    keyfn=(lambda x:iso(utc(x))) if hourly else (lambda x:utc(x).strftime('%Y-%m'))
    for h in series:
        period=keyfn(h['timestamp_utc'])
        load=float(h['electrolyser_load_mwh'])
        price=float(h['plant_day_ahead_price_eur_mwh']); ets=float(h['ets_allowance_eur_tco2'])
        # Article 6 price exception: such load is not obliged to match an allocated PPA hour.
        if not (price<=20 or price<0.36*ets):demand[period]+=load
        supply[keyfn(h['renewable_supply_timestamp_utc'])]+=float(h['allocated_ppa_supply_mwh'])
    return all(supply[p]+1e-7>=val for p,val in demand.items())

def geographic(b,series):
    zone=b['producer_bidding_zone']; ren=b['energy_bidding_zone']
    if zone==ren:return True
    if frozenset((zone,ren)) not in CONNECTIONS:return False
    if not series:return False
    # Selected Art.7(1b) pathway: day-ahead price renewable-zone >= production-zone.
    # For monthly scenarios compare monthly average; hourly after 2030 compare each hour.
    hourly=utc(b['production_start_utc']).year>=2030 or bol(b['early_hourly_opt_in'])
    if hourly:
        return all(float(h['renewable_day_ahead_price_eur_mwh'])+1e-8>=float(h['plant_day_ahead_price_eur_mwh']) for h in series)
    prices=defaultdict(lambda:[[],[]])
    for h in series:
        k=utc(h['timestamp_utc']).strftime('%Y-%m')
        prices[k][0].append(float(h['renewable_day_ahead_price_eur_mwh']))
        prices[k][1].append(float(h['plant_day_ahead_price_eur_mwh']))
    return all(statistics.mean(p[0])+1e-8>=statistics.mean(p[1]) for p in prices.values())

def ghg_intensity(b):
    # Explicit accounting fields mirror Annex A headings of EU 2023/1185. Values are synthetic inputs.
    return (float(b['ei_elastic_gco2eq_mj'])+float(b['ei_rigid_gco2eq_mj'])
       -float(b['ei_ex_use_gco2eq_mj'])+float(b['ep_gco2eq_mj'])
       +float(b['etd_gco2eq_mj'])+float(b['eu_gco2eq_mj'])
       -float(b['eccs_gco2eq_mj']))

def evaluate(b,series):
    """Decision function receives *only* raw input records, not decision label/defect scenario."""
    intensity=ghg_intensity(b); savings=(EF-intensity)/EF*100
    yield_kg=float(b['hydrogen_output_kg'])/float(b['energy_input_mwh'])
    decisions={'additionality':additionality(b),'temporal':temporal(b,series),'geographic':geographic(b,series),
     'ghg':savings>=70-1e-9,'signature':verify_signature(b),'audit':b['audit_completed_at_utc']!='' and
         utc(b['audit_completed_at_utc'])<=utc(b['evaluation_timestamp_utc']),
     'yield':yield_kg<=22+1e-8}
    return {'batch_id':b['batch_id'],'eligible':all(decisions.values()),
      'failures':';'.join(k for k,v in decisions.items() if not v),
      'ghg_intensity_gco2eq_mj':round(intensity,6), 'ghg_savings_percent':round(savings,6),
      'production_yield_kg_per_mwh':round(yield_kg,6),
      'carbon_intensity_milli_gco2eq_mj':round(intensity*1000),**{f'{k}_pass':v for k,v in decisions.items()}}

def build_profile_lookup(path):
    if path is None:return None,None
    rows=read_csv(path)
    required={'zone','technology','timestamp_utc','generation_mw','day_ahead_price_eur_mwh','generation_source_url','price_source_url','source_year'}
    if not rows or not required.issubset(rows[0]):raise ValueError('ENTSO-E input missing schema; see README')
    lookup={}
    for r in rows:
        # Allow historical timestamps to drive counterfactual future-year experiment (not observed future data).
        ts=utc(r['timestamp_utc']); key=(r['zone'],r['technology'],ts.month,ts.day,ts.hour)
        mw=float(r['generation_mw']); price=float(r['day_ahead_price_eur_mwh'])
        if not math.isfinite(mw) or mw<0 or not math.isfinite(price):raise ValueError('Invalid ENTSO-E input')
        if not r['generation_source_url'] or not r['price_source_url'] or not r['source_year']:
            raise ValueError('Missing separate generation and price provenance fields')
        if key in lookup:raise ValueError('Duplicate hour in empirical input (multiple years unsupported); use one year')
        lookup[key]=(mw,price,r['generation_source_url'],r['source_year'],r['price_source_url'])
    filehash=sha(Path(path).read_bytes())
    return lookup,filehash

def profile_cf(ts,zone,source,rng,empirical):
    if empirical is None:
        # Synthetic conditional capacity factors, specifically NOT observed ENTSO-E data.
        day=ts.timetuple().tm_yday
        val=0.55+0.12*math.sin((day+ts.hour)/9)+0.06*rng.random()
        return min(0.9,max(0.27,val)),None,'SYNTHETIC',None
    key=(zone,source,ts.month,ts.day,ts.hour)
    if key not in empirical:raise ValueError(f'Missing empirical input for {key}; no synthetic fallback allowed')
    x=empirical[key]
    # Normalise by peak MW of zone/source data; this is a real-profile *shape*, not plant production.
    # precomputed outside to avoid excessive runtime; code calls global reference profile max.
    zone_peak=EMPIRICAL_PEAKS.get((zone,source),0.0)
    if zone_peak<=0:raise ValueError('Empty empirical generation profile')
    return x[0]/zone_peak,x[1],x[2],x[3]

EMPIRICAL_PEAKS={}
def generate(output,n,seed,profile_file=None):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    out=Path(output);out.mkdir(parents=True,exist_ok=True)
    rng=random.Random(seed)
    empirical,empirical_sha=build_profile_lookup(profile_file)
    EMPIRICAL_PEAKS.clear()
    if empirical:
        for key,value in empirical.items():
            pair=key[:2]; EMPIRICAL_PEAKS[pair]=max(EMPIRICAL_PEAKS.get(pair,0.0),value[0])
    profile_mode='ENTSOE_SHAPED_COUNTERFACTUAL' if empirical is not None else 'FULLY_SYNTHETIC_DEMO'
    batch_rows=[];hours=[];oracle=[];evaluation=[];assets=[];size_rows=[]
    for i in range(n):
        bid=f'RFNBO-H2-V2-{i+1:04d}'
        scenario=SCENARIOS[i%len(SCENARIOS)]
        # Deterministically disperse examples over times, regimes and seasonal windows.
        year=(2029 if scenario in ('temporal_monthly','boundary_age_pass','boundary_age_fail','month_edge_pass') else
              2030 if scenario in ('temporal_hourly','low_price_exception','boundary_ghg_pass','boundary_ghg_fail') else
              2038 if scenario in ('additionality_aid','additionality_exemption_expired') else 2029 if i%2==0 else 2030)
        month=(i*7%12)+1; day=3+(i*11%22)
        if scenario=='month_edge_pass':month,day=1,31
        if scenario=='dst_utc_boundary':month,day=10,27
        if scenario=='additionality_exemption_expired':month,day=1,15
        # Hour on UTC prevents local-time interpretation ambiguity.
        start=dt.datetime(year,month,day,8+(i%5),tzinfo=dt.timezone.utc)
        if scenario=='month_edge_pass':start=start.replace(hour=22)
        if scenario=='dst_utc_boundary':
            from zoneinfo import ZoneInfo
            # Last Sunday of October, Berlin CEST/CET overlap. Data remain unambiguous UTC.
            last_day=calendar.monthrange(year,10)[1]
            last_sunday=last_day-(dt.date(year,10,last_day).weekday()+1)%7
            start=dt.datetime(year,10,last_sunday,0,tzinfo=dt.timezone.utc)
        span=4+(i*5%13)
        end=start+dt.timedelta(hours=span)
        fuel_comm=dt.date(year-2,month,min(day,28)) if year<2038 else dt.date(year-4,month,min(day,28))
        if scenario in ('transitional_exemption','additionality_exemption_expired'):fuel_comm=dt.date(2027,3,15)
        if scenario in ('additionality_age','boundary_age_fail','boundary_age_pass'):
            fuel_comm=dt.date(2028,2,15) # outside pre-2028 exemption, before all production cases
        if scenario in ('additionality_age','boundary_age_fail'):
            # renewable asset > 36 months earlier than fuel commissioning, outside exemption.
            ren_comm=month_minus(fuel_comm,37)
        elif scenario=='boundary_age_pass': ren_comm=month_minus(fuel_comm,36)
        else:ren_comm=month_minus(fuel_comm,6)
        if scenario in ('transitional_exemption','additionality_exemption_expired'):ren_comm=dt.date(2019,1,1)
        if ren_comm>start.date() or fuel_comm>start.date():raise AssertionError('chronology')
        zone=ZONES[i%len(ZONES)]; ren_zone=zone
        if scenario in ('geographic_price','geographic_cross_zone_pass'):
            zone,ren_zone='DE_LU','FR'
        if scenario=='geographic_unconnected':ren_zone='NL' if zone=='FR' else 'FR' if zone=='NL' else 'FR'
        # ensure disconnected for test by explicit pair FR<->NL only; use these zones for guaranteed failure
        if scenario=='geographic_unconnected':zone,ren_zone='FR','NL'
        load_mw=round(1.4+((i*11)%40)/10,3)
        energy=round(load_mw*span,6)
        specific=54.0+((i*7)%9)*0.5 # 54-58 kWh/kg, physics-based illustrative normal interval
        yld=1000/specific
        if scenario=='yield_fail':yld=23.0
        if scenario=='boundary_yield_pass':yld=22.00
        if scenario=='boundary_yield_fail':yld=22.01
        hydrogen=round(energy*yld,8)
        aid=scenario in ('additionality_aid','transitional_exemption')
        ppa=scenario!='missing_ppa'
        signature_key=Ed25519PrivateKey.from_private_bytes(hashlib.sha256(f'PUBLIC_DEMO_ONLY|{seed}|{i}'.encode()).digest())
        public_key=signature_key.public_key().public_bytes(serialization.Encoding.Raw,serialization.PublicFormat.Raw).hex()
        # Synthetic documents in 1/4/16 KiB classes support *later* E6 gas experiments;
        # these cannot substitute for measured industrial evidence-file sizes.
        evidence={'batch_id':bid,'plant_zone':zone,'start_utc':iso(start),'end_utc':iso(end),
                  'electricity_mwh':energy,'hydrogen_kg':hydrogen,
                  'note':'synthetic experimental evidence, not a certifier-issued production certificate'}
        document_class=(1024,4096,16384)[i%3]
        erng=random.Random(seed*1000+i)
        evidence['synthetic_padding']=''
        empty_bytes=json.dumps(evidence,sort_keys=True,separators=(',',':')).encode()
        if len(empty_bytes)>document_class:raise ValueError('evidence base larger than size class')
        evidence['synthetic_padding']=''.join(erng.choice('0123456789abcdef') for _ in range(document_class-len(empty_bytes)))
        evidence_bytes=json.dumps(evidence,sort_keys=True,separators=(',',':')).encode()
        assert len(evidence_bytes)==document_class
        evsha=sha(evidence_bytes)
        evdir=out/'evidence_sample';evdir.mkdir(exist_ok=True)
        evpath=evdir/(bid+'.json');evpath.write_bytes(evidence_bytes)
        size_rows.append({'batch_id':bid,'filename':evpath.name,'sha256':evsha,
            'file_size_bytes':len(evidence_bytes),'evidence_nominal_class_bytes':document_class,
            'evidence_type':'synthetic_test_only'})
        # Simulated inventory components are sampled independently, not split from a pre-labelled GHG percentage.
        # Only deliberate boundary/failure scenarios override one input component for controlled tests.
        el_input=round(4.0+((i*13)%90)/10,7)
        rigid=round(0.7+((i*3)%20)/10,7)
        process=round(1.1+((i*7)%35)/10,7)
        transport=round(0.2+((i*11)%12)/10,7)
        if scenario=='ghg_fail':process=35.0
        if scenario in ('boundary_ghg_pass','boundary_ghg_fail'):
            threshold_intensity=28.20 if scenario=='boundary_ghg_pass' else 28.2094
            process=round(threshold_intensity-el_input-rigid-transport,7)
        audit='' if scenario=='audit_open' else iso(start+dt.timedelta(hours=span,minutes=20))
        eva_time=iso(end+dt.timedelta(hours=2))
        row={'batch_id':bid,'producer_id':f'P{1+i%12:03d}','producer_bidding_zone':zone,'energy_bidding_zone':ren_zone,
            'production_start_utc':iso(start),'production_end_utc':iso(end),'electrolyser_commissioning_date':fuel_comm.isoformat(),
            'renewable_commissioning_date':ren_comm.isoformat(),'post_2028_capacity_addition':False,
            'ppa_signed':ppa,'contracted_ppa_mwh':f'{energy*1.25:.6f}','renewable_electricity_claimed':True,
            'renewable_receives_prohibited_aid':aid,'early_hourly_opt_in':False,
            'renewable_installation_id':f'RE-V2-{i+1:04d}', 'energy_source':TECH,
            'electricity_source_profile':profile_mode,'day_ahead_price_data_origin':('HISTORICAL_REPLAY_WITH_CONTROLLED_MUTATIONS' if empirical else 'SYNTHETIC_SCENARIO'),
            'profile_reference_year':str(year) if empirical is None else 'HISTORICAL_YEAR_REPLAY',
            'energy_input_mwh':f'{energy:.6f}','hydrogen_output_kg':f'{hydrogen:.8f}',
            'ei_elastic_gco2eq_mj':f'{el_input:.7f}','ei_rigid_gco2eq_mj':f'{rigid:.7f}',
            'ei_ex_use_gco2eq_mj':'0','ep_gco2eq_mj':f'{process:.7f}',
            'etd_gco2eq_mj':f'{transport:.7f}','eu_gco2eq_mj':'0','eccs_gco2eq_mj':'0',
            'evidence_sha256':evsha,'signer_public_key_hex':public_key,'signature_hex':'',
            'audit_completed_at_utc':audit,'evaluation_timestamp_utc':eva_time,
            'ppa_id':f'PPA-V2-{i+1:04d}', 'asset_capacity_mw':'', 'reference_generation_source_url':'',
            'data_profile_mode':profile_mode}
        # signature generated on actual raw inputs; tampering is introduced after signing.
        sig=signature_key.sign(signature_bytes(row)).hex()
        if scenario=='signature_missing':sig=''
        elif scenario=='signature_tampered':sig=('%02x'%(int(sig[:2],16)^1))+sig[2:]
        row['signature_hex']=sig
        if scenario=='multi_defect':row['ppa_signed']=False;row['audit_completed_at_utc']=''
        # Simulated dedicated asset per batch; PPA allocation does not double-spend renewable supply across batches.
        cf_vals=[];prof=[]
        for j in range(span):
            t=start+dt.timedelta(hours=j)
            cf,empprice,source_url,src_year=profile_cf(t,ren_zone,TECH,rng,empirical)
            if empirical is not None and cf<0.10:
                # Fail fast instead of quietly fabricating eligible supply in unavailable hours.
                raise ValueError(f'ENTSO-E profile capacity factor below 0.10 for {bid} at {iso(t)}; choose a different production window')
            cf_vals.append(cf);prof.append((t,cf,empprice,source_url,src_year))
        # Ensure capacity supports claimed allocation for entire interval (not exceeding plant output).
        cap=round(load_mw*1.5/min(cf_vals),3)
        row['asset_capacity_mw']=f'{cap:.3f}'
        if empirical is not None:row['reference_generation_source_url']=prof[0][3];row['profile_reference_year']=prof[0][4]
        for t,cf,empprice,source_url,src_year in prof:
            if empirical is None:
                plantprice=round(35+((i*5+t.hour*7)%40),3)
                renprice=plantprice
                price_origin='SYNTHETIC_SCENARIO'
                price_source_url=''
            else:
                # Empirical file is a deliberate join of actual generation and real day-ahead prices.
                plant_key=(zone,TECH,t.month,t.day,t.hour)
                ren_key=(ren_zone,TECH,t.month,t.day,t.hour)
                if plant_key not in empirical or ren_key not in empirical:
                    raise ValueError(f'No empirical zone-price observation for {plant_key}/{ren_key}')
                plantprice=empirical[plant_key][1]
                renprice=empirical[ren_key][1]
                price_origin='ENTSOE_HISTORICAL_PRICE_REPLAY'
                price_source_url=empirical[plant_key][4]
            # Deliberate counterfactual perturbations are marked; never mislabel as observed prices.
            if scenario=='geographic_price':
                renprice=plantprice-5
                price_origin='CONTROLLED_PRICE_INJECTION' if empirical else 'SYNTHETIC_SCENARIO'
            if scenario=='geographic_cross_zone_pass':
                renprice=plantprice+5
                price_origin='CONTROLLED_PRICE_INJECTION' if empirical else 'SYNTHETIC_SCENARIO'
            # Cross-zone passing cases not used in this demo; enable in future with renprice > plantprice.
            supply=round(cap*cf,6)
            if scenario=='renewable_shortfall':supply=round(load_mw*0.3,6)
            if scenario=='hour_edge_fail':supply=0.0
            if scenario=='low_price_exception':
                supply=0.0;plantprice=10.0
                price_origin='CONTROLLED_PRICE_INJECTION' if empirical else 'SYNTHETIC_SCENARIO'
            if scenario=='multi_defect':supply=0.0
            supply_t=t
            if scenario=='temporal_monthly':supply_t=t-dt.timedelta(days=32)
            if scenario in ('temporal_hourly','hour_edge_fail'):supply_t=t+dt.timedelta(hours=1)
            # Distinguish load time from renewable allocation time, needed for Art.6 computations.
            hours.append({'batch_id':bid,'timestamp_utc':iso(t),'electrolyser_load_mwh':f'{load_mw:.6f}',
                'renewable_supply_timestamp_utc':iso(supply_t),'renewable_generation_available_mwh':f'{cap*cf:.6f}',
                'allocated_ppa_supply_mwh':f'{supply:.6f}', 'plant_day_ahead_price_eur_mwh':f'{plantprice:.3f}',
                'renewable_day_ahead_price_eur_mwh':f'{renprice:.3f}', 'ets_allowance_eur_tco2':'75.0',
                'profile_source':profile_mode,'price_data_origin':price_origin,
                'day_ahead_price_reference_source_url':price_source_url,
                'generation_reference_source_url':source_url or '',
                'generation_reference_year':src_year or ''})
        # Intentionally keep input data separate from oracle scenario and output decision.
        batch_rows.append(row)
        assets.append({'installation_id':row['renewable_installation_id'],'technology':TECH,'bidding_zone':ren_zone,
           'commissioning_date':ren_comm.isoformat(),'prohibited_aid':aid,'nameplate_capacity_mw':f'{cap:.3f}',
           'ppa_id':row['ppa_id'],'source_profile':profile_mode})
        expected=FAIL_EXPECTED.get(scenario)
        if scenario=='multi_defect':expected='additionality;temporal;audit'
        oracle.append({'batch_id':bid,'injected_scenario':scenario,
           'expected_failures':expected or '',
           'expected_eligible':expected is None,'oracle_origin':'independent scenario specification, NOT engine-generated'})
    by_id=defaultdict(list)
    for h in hours:by_id[h['batch_id']].append(h)
    # Score via standalone engine. No oracle/decision supplied as input.
    for row in batch_rows:
        result=evaluate(row,by_id[row['batch_id']]);evaluation.append(result)
    mismatches=[]
    for expected,computed in zip(oracle,evaluation):
        if (bol(expected['expected_eligible']) != computed['eligible'] or
            set(expected['expected_failures'].split(';'))-{''} != set(computed['failures'].split(';'))-{''}):
            mismatches.append({'batch_id':expected['batch_id'],'scenario':expected['injected_scenario'],
              'expected_eligible':expected['expected_eligible'],'computed_eligible':computed['eligible'],
              'actual_failures':computed['failures']})
    write_csv(out/'batches_v2.csv',batch_rows)
    write_csv(out/'hourly_operations_v2.csv',hours)
    write_csv(out/'renewable_installations_v2.csv',assets)
    write_csv(out/'evidence_file_manifest_v2.csv',size_rows)
    write_csv(out/'evaluation_results_v2.csv',evaluation)
    (out/'evaluation_only').mkdir(exist_ok=True)
    write_csv(out/'evaluation_only'/'injection_log_ground_truth.csv',oracle)
    write_csv(out/'evaluation_only'/'oracle_mismatches.csv',mismatches,
      ['batch_id','scenario','expected_eligible','computed_eligible','actual_failures'])
    counts=Counter(x['eligible'] for x in evaluation)
    outcomes={'n':n,'eligible':counts[True],'rejected':counts[False],'oracle_mismatches':len(mismatches),
      'scenarios':dict(Counter(x['injected_scenario'] for x in oracle))}
    meta={'dataset_version':'E1-v2.0-research-prototype','generator_sha256':sha(Path(__file__).read_bytes()),'seed':seed,'batch_count':n,
      'data_profile_mode':profile_mode,'profile_csv_sha256':empirical_sha,'created_utc':iso(dt.datetime.now(dt.timezone.utc)),
      'synthetic_data_disclosure':'Generated by seeded Python scripts. Synthetic electricity price, production, emissions and governance scenarios. No industrial certification evidence.',
      'scope':'Selected grid-PPA pathway in 2023/1184; illustrative emissions accounting inputs following Annex headings of 2023/1185; NOT comprehensive RFNBO qualification.',
      'electricity_data_caveat':'ENTSO-E data requires authorised export. Empirical option uses historical observed generation/price as reference shapes for hypothetical future operations. Deliberate price mutations are labelled per hour.',
      'output_counts':outcomes,'regulatory_sources':[PUBLIC_REG_1184,PUBLIC_REG_1185],
      'file_hashes':{p.name:sha(p.read_bytes()) for p in sorted(out.glob('*.csv'))}}
    (out/'dataset_manifest.json').write_text(json.dumps(meta,indent=2),encoding='utf-8')
    return meta

if __name__=='__main__':
    ap=argparse.ArgumentParser(); ap.add_argument('--output',default='data_demo');ap.add_argument('--seed',type=int,default=SEED)
    ap.add_argument('--n',type=int,default=350);ap.add_argument('--profile-file',default=None)
    args=ap.parse_args()
    report=generate(args.output,args.n,args.seed,args.profile_file)
    print(json.dumps(report['output_counts'],indent=2))
    if report['output_counts']['oracle_mismatches']:
        raise SystemExit('INCOMPLETE: oracle discrepancies - investigate before manuscript use')
