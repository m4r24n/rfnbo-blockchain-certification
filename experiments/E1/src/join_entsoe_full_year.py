#!/usr/bin/env python3
"""Join normalized ENTSO-E wind generation + SDAC day-ahead prices by exact UTC quarter/hour.

Checks uniqueness, full source-year coverage, and zone match. Retains
per-record generation imputation quality flags and original 15-minute prices.
Only standard library is required.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import statistics
from collections import Counter
from pathlib import Path

UTC=dt.timezone.utc
GEN_SOURCE='https://transparency.entsoe.eu/generation/r2/actualGenerationPerProductionType/show'
PRICE_SOURCE='https://transparency.entsoe.eu/'
QUARTER_COLS=['zone','technology','timestamp_utc','generation_mw','day_ahead_price_eur_mwh',
              'generation_value_status','generation_source_url','price_source_url','source_year']
HOUR_COLS=['zone','technology','timestamp_utc','generation_mw','day_ahead_price_eur_mwh',
           'generation_data_quality','generation_observed_quarters','generation_interpolated_quarters',
           'generation_source_url','price_source_url','source_year']


def digest(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for part in iter(lambda:f.read(1024*1024),b''):
            h.update(part)
    return h.hexdigest()


def load(path,column_name):
    d={}
    with open(path,'r',encoding='utf-8-sig',newline='') as f:
        for row in csv.DictReader(f):
            t=row['timestamp_utc']
            if t in d:raise ValueError(f'Duplicate {column_name} timestamp: {t}')
            if row['zone']!='DE_LU':raise ValueError(f'Unexpected {column_name} zone {row["zone"]!r}')
            if not t.endswith('Z'):raise ValueError(f'Non-UTC {column_name} timestamp: {t}')
            d[t]=row
    return d


def write_csv(path,columns,rows):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=columns,lineterminator='\n');w.writeheader();w.writerows(rows)


def join(generation_path,price_path,output_path,granularity_minutes,source_year=2025,allow_missing_generation=False):
    if granularity_minutes not in (15,60):raise ValueError('Resolution must be 15 or 60 minutes')
    gen=load(generation_path,'generation'); prices=load(price_path,'price')
    if gen.keys()!=prices.keys():
        raise ValueError(f'Timestamp mismatch: {len(gen.keys()-prices.keys())} only generation, '
                         f'{len(prices.keys()-gen.keys())} only price; examples: '
                         f'{list(gen.keys()-prices.keys())[:3]} / {list(prices.keys()-gen.keys())[:3]}')
    times=sorted(gen)
    expected_hours=8784 if source_year%4==0 and (source_year%100!=0 or source_year%400==0) else 8760
    expected_size=expected_hours*(60//granularity_minutes)
    if len(times)!=expected_size:
        raise ValueError(f'Unexpected year coverage: {len(times)} records vs expected {expected_size}')
    delta=dt.timedelta(minutes=granularity_minutes)
    for a,b in zip(times,times[1:]):
        if dt.datetime.fromisoformat(b.replace('Z','+00:00'))-dt.datetime.fromisoformat(a.replace('Z','+00:00'))!=delta:
            raise ValueError(f'Missing interval between {a} and {b}')
    expected_first=dt.datetime(source_year,1,1,tzinfo=dt.timezone(dt.timedelta(hours=1))).astimezone(UTC)
    expected_last_exclusive=dt.datetime(source_year+1,1,1,tzinfo=dt.timezone(dt.timedelta(hours=1))).astimezone(UTC)
    if dt.datetime.fromisoformat(times[0].replace('Z','+00:00'))!=expected_first or \
       dt.datetime.fromisoformat(times[-1].replace('Z','+00:00'))+delta != expected_last_exclusive:
        raise ValueError('Source-year start/end mismatch')
    result=[]; flags=Counter();neg_prices=0
    for timestamp in times:
        a,b=gen[timestamp],prices[timestamp]
        if a.get('source_year')!=str(source_year) or b.get('source_year')!=str(source_year):
            raise ValueError(f'Unexpected source year at {timestamp}')
        try:price=float(b['day_ahead_price_eur_mwh'])
        except (ValueError,TypeError) as e:raise ValueError(f'Non-numeric price at {timestamp}') from e
        if not math.isfinite(price):raise ValueError(f'Invalid price at {timestamp}')
        neg_prices+=int(price<0)
        rawgen=a.get('generation_mw','')
        if not rawgen and not allow_missing_generation:raise ValueError(f'Missing generation at {timestamp}')
        if rawgen:
            try:mw=float(rawgen)
            except (ValueError,TypeError) as e:raise ValueError(f'Non-numeric generation at {timestamp}') from e
            if not math.isfinite(mw) or mw<0:raise ValueError(f'Invalid generation at {timestamp}')
        if granularity_minutes==15:
            flag=a.get('value_status','unknown')
            output={'zone':'DE_LU','technology':a.get('technology','Wind Onshore'),
                    'timestamp_utc':timestamp,'generation_mw':rawgen,
                    'day_ahead_price_eur_mwh':b['day_ahead_price_eur_mwh'],
                    'generation_value_status':flag,
                    'generation_source_url':a.get('generation_source_url',GEN_SOURCE),
                    'price_source_url':b.get('price_source_url',PRICE_SOURCE),'source_year':str(source_year)}
        else:
            flag=a.get('quality_flag','unknown')
            output={'zone':'DE_LU','technology':a.get('technology','Wind Onshore'),
                    'timestamp_utc':timestamp,'generation_mw':rawgen,
                    'day_ahead_price_eur_mwh':b['day_ahead_price_eur_mwh'],
                    'generation_data_quality':flag,
                    'generation_observed_quarters':a.get('observed_quarters',''),
                    'generation_interpolated_quarters':a.get('interpolated_quarters',''),
                    'generation_source_url':a.get('generation_source_url',GEN_SOURCE),
                    'price_source_url':b.get('price_source_url',PRICE_SOURCE),'source_year':str(source_year)}
        flags[flag]+=1
        result.append(output)
    write_csv(output_path,QUARTER_COLS if granularity_minutes==15 else HOUR_COLS,result)
    report={'resolution_minutes':granularity_minutes,'record_count':len(result),
            'utc_start':times[0],'utc_end_inclusive':times[-1],
            'negative_price_records':neg_prices,'generation_quality_flags':dict(flags),
            'source_generation_file':Path(generation_path).name,'source_generation_sha256':digest(generation_path),
            'source_price_file':Path(price_path).name,'source_price_sha256':digest(price_path),
            'joined_file':Path(output_path).name,'joined_sha256':digest(output_path),
            'source_year':source_year,
            'limitation':'Bidding-zone generation and day-ahead price are not evidence of a particular PPA asset or contractual electricity supply.'}
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--generation',required=True);p.add_argument('--prices',required=True)
    p.add_argument('--output',required=True);p.add_argument('--report',required=True)
    p.add_argument('--resolution-minutes',type=int,choices=(15,60),default=60)
    p.add_argument('--source-year',type=int,default=2025)
    p.add_argument('--allow-missing-generation',action='store_true')
    a=p.parse_args()
    report=join(a.generation,a.prices,a.output,a.resolution_minutes,a.source_year,a.allow_missing_generation)
    Path(a.report).parent.mkdir(parents=True,exist_ok=True)
    Path(a.report).write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    print(f"PASS: matched {report['record_count']:,} UTC {a.resolution_minutes}-minute intervals; quality {report['generation_quality_flags']}")

if __name__=='__main__':main()
