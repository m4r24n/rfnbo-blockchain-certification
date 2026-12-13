#!/usr/bin/env python3
"""Selected grid-PPA experimental RFNBO rule engine (E1). NOT legal certification.

Raw inputs only. No scenario or expected label used. ENTSO-E zone-generation
profiles are scaled simulated asset outputs, not plant-meter evidence.
"""
from __future__ import annotations
from collections import defaultdict
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
import math
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
from . import generate_dataset_v2 as legacy

TOL=1e-6
ZONES=frozenset(('DE_LU','FR'))
LOCAL=ZoneInfo('Europe/Berlin') # Both selected zones use CET/CEST
RULES=('additionality','temporal','geographic','ghg','signature','audit','yield')

def safe_nonnegative(x, field):
    try: f=float(x)
    except (ValueError,TypeError): raise ValueError(f'{field} is not numeric')
    if not math.isfinite(f) or f<0:raise ValueError(f'{field} must be finite nonnegative')
    return f

def finite_price(x):
    p=float(x)
    if not math.isfinite(p):raise ValueError('Price must be finite')
    return p

def time(s): return legacy.utc(s)
def month(s): return time(s).astimezone(LOCAL).strftime('%Y-%m')
def hour(s): return time(s).replace(minute=0,second=0,microsecond=0).isoformat()

def market_hour_exception(h):
    """Conservative four-quarter screening, not a substitute for official SDAC hour prices.

    ETS allowance is a deliberately assumed scenario parameter, not sourced historical ETS.
    """
    try:
        q=h['plant_price_quarters_json']
        import json
        prices=json.loads(q) if isinstance(q,str) else q
        ets=safe_nonnegative(h['ets_allowance_eur_tco2'],'ETS allowance')
        return len(prices)==4 and all(math.isfinite(float(p)) and (float(p)<=20 or float(p)<0.36*ets) for p in prices)
    except (KeyError,ValueError,TypeError):return False

def assess(b,rows):
    if b['producer_bidding_zone'] not in ZONES or b['energy_bidding_zone'] not in ZONES:
        raise ValueError('Only DE_LU and FR evaluated in E1 final two-zone scope')
    if not rows:raise ValueError('Empty hourly records')
    start=time(b['production_start_utc']); end=time(b['production_end_utc'])
    if end<=start:raise ValueError('Bad production interval')
    ordered=sorted(rows,key=lambda x:time(x['timestamp_utc']))
    expected_hours=int((end-start).total_seconds()//3600)
    if len(ordered)!=expected_hours or any(time(h['timestamp_utc'])!=start.__add__(__import__('datetime').timedelta(hours=j)) for j,h in enumerate(ordered)):
        raise ValueError('Production hours incomplete or duplicated')
    demand=safe_nonnegative(b['energy_input_mwh'],'batch energy')
    contracted=safe_nonnegative(b['contracted_ppa_mwh'],'contracted amount')
    total_load=0.; total_alloc=0.
    month_d=defaultdict(float);month_s=defaultdict(float)
    hour_d=defaultdict(float);hour_s=defaultdict(float)
    quality=[]
    for h in ordered:
        load=safe_nonnegative(h['electrolyser_load_mwh'],'load');alloc=safe_nonnegative(h['allocated_ppa_supply_mwh'],'allocated')
        available=safe_nonnegative(h['renewable_generation_available_mwh'],'available')
        if alloc>available+TOL:raise ValueError('An allocation exceeds modelled generated electricity')
        total_load+=load;total_alloc+=alloc
        x=h['timestamp_utc']; t=h['renewable_supply_timestamp_utc']
        if not market_hour_exception(h):
            month_d[month(x)]+=load;hour_d[hour(x)]+=load
        month_s[month(t)]+=alloc;hour_s[hour(t)]+=alloc
        quality.append(h.get('data_quality','observed'))
    if abs(total_load-demand)>1e-4:raise ValueError('Batch energy disagrees with hourly demand')
    if any(x!='observed' for x in quality):raise ValueError('Nonobserved input used; no imputation permitted')
    # Article 5: evidence of physical generation equivalence and contract volume (here simulated).
    fuel=date.fromisoformat(b['electrolyser_commissioning_date'])
    renewable=date.fromisoformat(b['renewable_commissioning_date'])
    chronological=fuel<=start.date() and renewable<=start.date()
    exempt=(fuel<date(2028,1,1) and start.date()<date(2038,1,1)
            and not legacy.bol(b.get('post_2028_capacity_addition',False)))
    age_aid=(exempt or (renewable>=legacy.month_minus(fuel,36)
            and not legacy.bol(b['renewable_receives_prohibited_aid'])))
    additional=(legacy.bol(b['ppa_signed']) and legacy.bol(b['renewable_electricity_claimed'])
                and chronological and contracted+TOL>=demand
                and total_alloc+TOL>=demand and age_aid)
    hourly=(start.year>=2030 or legacy.bol(b.get('early_hourly_opt_in',False)))
    d,s=(hour_d,hour_s) if hourly else (month_d,month_s)
    temporal=all(s[key]+TOL>=val for key,val in d.items())
    # Geographic choice restricted to same-zone and DE-FR cross-border price pathway.
    # Conservative operational policy: every production hour must have ren-zone >= plant-zone.
    if b['producer_bidding_zone']==b['energy_bidding_zone']:
        geographic=True
    else:
        geographic=all(finite_price(h['renewable_day_ahead_price_eur_mwh'])+TOL>=
                       finite_price(h['plant_day_ahead_price_eur_mwh']) for h in ordered)
    emissions=legacy.ghg_intensity(b)
    savings=(94-emissions)/94*100
    yield_=safe_nonnegative(b['hydrogen_output_kg'],'output')/demand
    audit=bool(b['audit_completed_at_utc']) and time(b['audit_completed_at_utc'])<=time(b['evaluation_timestamp_utc'])
    decisions={'additionality':additional,'temporal':temporal,'geographic':geographic,
       'ghg':savings+1e-8>=70,'signature':legacy.verify_signature(b),'audit':audit,'yield':yield_<=22+1e-8}
    return {'batch_id':b['batch_id'],'eligible':all(decisions.values()),
        'failures':';'.join(k for k in RULES if not decisions[k]),
        'electricity_claim_mwh':round(demand,6),'allocated_renewable_mwh':round(total_alloc,6),
        'ghg_intensity_gco2eq_mj':round(emissions,6), 'ghg_savings_percent':round(savings,6),
        'carbon_intensity_milli_gco2eq_mj':round(emissions*1000),
        'yield_kg_per_mwh':round(yield_,6),'temporal_regime':'hourly' if hourly else 'monthly',
        **{f'{k}_pass':decisions[k] for k in RULES}}
