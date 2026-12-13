#!/usr/bin/env python3
"""Second E1 rule calculation for controlled cross-check, not accredited truth.

Independently reconstructs decisions from source fields; does NOT import the
candidate engine, prediction CSV or injected scenario labels. It applies the
same explicitly selected simulated-PPA pathway, not all EU RFNBO pathways.
"""
import datetime as dt, calendar, json, math, sys
from collections import defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo
sys.path.insert(0,str(Path(__file__).resolve().parent))
import generate_dataset_v2 as legacy
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

LOCAL=ZoneInfo('Europe/Paris')
NAMES=('additionality','temporal','geographic','ghg','signature','audit','yield')

def clock(s):return dt.datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(dt.timezone.utc)
def tru(x):return str(x).strip().lower() in ('true','1','yes')
def prior_month(date,month_count):
    ix=date.year*12+date.month-1-month_count
    yy,mm=divmod(ix,12);mm+=1
    return dt.date(yy,mm,min(date.day,calendar.monthrange(yy,mm)[1]))

def oracle(b,rows):
    supply_by_period=defaultdict(float);demand_by_period=defaultdict(float)
    start=clock(b['production_start_utc']);fuel=dt.date.fromisoformat(b['electrolyser_commissioning_date'])
    asset=dt.date.fromisoformat(b['renewable_commissioning_date'])
    hourly=start.year>=2030 or tru(b['early_hourly_opt_in'])
    def pkey(x):
        t=clock(x)
        return t.replace(minute=0,second=0,microsecond=0).isoformat() if hourly else t.astimezone(LOCAL).strftime('%Y%m')
    claimed=float(b['energy_input_mwh']); load=0; allocated=0; geo_valid=True
    for r in rows:
        l=float(r['electrolyser_load_mwh']); a=float(r['allocated_ppa_supply_mwh']);g=float(r['renewable_generation_available_mwh'])
        load+=l;allocated+=a
        if a>g+1e-6 or l<0 or a<0:raise ValueError('Inconsistent physical quantities')
        q=json.loads(r['plant_price_quarters_json']);ets=float(r['ets_allowance_eur_tco2'])
        low= len(q)==4 and all(float(price)<=20 or float(price)<0.36*ets for price in q)
        if not low:demand_by_period[pkey(r['timestamp_utc'])]+=l
        supply_by_period[pkey(r['renewable_supply_timestamp_utc'])]+=a
        if b['producer_bidding_zone']!=b['energy_bidding_zone']:
            geo_valid&=(float(r['renewable_day_ahead_price_eur_mwh'])+1e-6>=float(r['plant_day_ahead_price_eur_mwh']))
    if abs(load-claimed)>1e-4:raise ValueError('Reported batch energy and loads disagree')
    pre_exempt=(fuel<dt.date(2028,1,1) and start.date()<dt.date(2038,1,1)
                and not tru(b['post_2028_capacity_addition']))
    asset_test=(pre_exempt or (asset>=prior_month(fuel,36) and not tru(b['renewable_receives_prohibited_aid'])))
    add=(tru(b['ppa_signed']) and tru(b['renewable_electricity_claimed']) and
         asset<=start.date() and fuel<=start.date() and
         float(b['contracted_ppa_mwh'])>=claimed-1e-6 and allocated>=claimed-1e-6 and asset_test)
    temp=all(supply_by_period[k]>=v-1e-6 for k,v in demand_by_period.items())
    e_input=float(b['ei_elastic_gco2eq_mj'])+float(b['ei_rigid_gco2eq_mj'])-float(b['ei_ex_use_gco2eq_mj'])
    emission=e_input+float(b['ep_gco2eq_mj'])+float(b['etd_gco2eq_mj'])+float(b['eu_gco2eq_mj'])-float(b['eccs_gco2eq_mj'])
    ghg=(1-emission/94)>=0.70-1e-10
    sigdata=json.dumps({'batch_id':b['batch_id'],'energy_input_mwh':b['energy_input_mwh'],
      'hydrogen_output_kg':b['hydrogen_output_kg'],'evidence_sha256':b['evidence_sha256']},
      sort_keys=True,separators=(',',':')).encode()
    try:
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(b['signer_public_key_hex'])).verify(
            bytes.fromhex(b['signature_hex']),sigdata)
        sig=True
    except Exception:sig=False
    audit=bool(b['audit_completed_at_utc']) and clock(b['audit_completed_at_utc'])<=clock(b['evaluation_timestamp_utc'])
    res={'additionality':bool(add),'temporal':bool(temp),'geographic':bool(geo_valid),
       'ghg':bool(ghg),'signature':sig,'audit':bool(audit),
       'yield':float(b['hydrogen_output_kg'])/claimed<=22+1e-8}
    return {'batch_id':b['batch_id'],'eligible':all(res.values()),**{f'{k}_pass':v for k,v in res.items()}}
