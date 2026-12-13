#!/usr/bin/env python3
"""Strict 2025 France ENTSO-E wind/price UTC join (15 min or hourly).

Never imputes missing wind observations. Sources: normalized France generation
and France Energy Prices TR12.1.D ('Without Sequence'). Compatible with Python 3.9+.
This is input-data alignment, NOT certification or RFNBO compliance assessment.
"""
from __future__ import annotations
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
from collections import Counter
from pathlib import Path

UTC = dt.timezone.utc
QUARTER_COLS = ['zone','technology','timestamp_utc','generation_mw','day_ahead_price_eur_mwh',
                'generation_value_status','generation_source_url','price_source_url','source_year']
HOUR_COLS = ['zone','technology','timestamp_utc','generation_mw','day_ahead_price_eur_mwh',
             'generation_data_quality','generation_observed_quarters','generation_interpolated_quarters',
             'generation_source_url','price_source_url','source_year']


def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()


def read_rows(path,kind,zone='FR'):
    records={}
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        required={'zone','timestamp_utc','source_year'} | ({'generation_mw'} if kind=='generation' else {'day_ahead_price_eur_mwh'})
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError(f'Missing {kind} columns: {required-set(reader.fieldnames or ())}')
        for idx,row in enumerate(reader,start=2):
            if row['zone']!=zone:
                raise ValueError(f'Unexpected {kind} zone on row {idx}: {row["zone"]!r} expected {zone}')
            key=row['timestamp_utc']
            try:
                parsed=dt.datetime.fromisoformat(key.replace('Z','+00:00'))
            except ValueError as e:
                raise ValueError(f'Invalid {kind} timestamp {key} on row {idx}') from e
            if parsed.utcoffset()!=dt.timedelta(0) or not key.endswith('Z'):
                raise ValueError(f'{kind} timestamps must be UTC Z')
            if key in records:raise ValueError(f'Duplicate {kind} timestamp {key}')
            records[key]=row
    return records


def write_csv(path,columns,rows):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',newline='',encoding='utf-8') as f:
        wr=csv.DictWriter(f,fieldnames=columns,lineterminator='\n');wr.writeheader();wr.writerows(rows)


def join(generation_path,price_path,output_path,report_path,
         minutes=60,source_year=2025,require_full_year=True,allow_missing_generation=True):
    if minutes not in (15,60):raise ValueError('Interval must be 15 or 60 minutes')
    gen=read_rows(generation_path,'generation')
    price=read_rows(price_path,'price')
    if gen.keys()!=price.keys():
        raise ValueError(f'Timestamp mismatch: generation-only {len(gen.keys()-price.keys())}, price-only {len(price.keys()-gen.keys())}')
    times=sorted(gen)
    if not times:raise ValueError('Empty data')
    step=dt.timedelta(minutes=minutes)
    parsed=[dt.datetime.fromisoformat(t.replace('Z','+00:00')) for t in times]
    if any((b-a)!=step for a,b in zip(parsed,parsed[1:])):
        raise ValueError('Missing or unexpected timestamp intervals')
    if any(t.minute % minutes for t in parsed):
        raise ValueError('UTC timestamps not aligned to requested resolution')
    if require_full_year:
        start=dt.datetime(source_year,1,1,tzinfo=dt.timezone(dt.timedelta(hours=1))).astimezone(UTC)
        end=dt.datetime(source_year+1,1,1,tzinfo=dt.timezone(dt.timedelta(hours=1))).astimezone(UTC)
        expected_count=int((end-start)/step)
        if len(times)!=expected_count or parsed[0]!=start or parsed[-1]+step!=end:
            raise ValueError(f'Incomplete source-year coverage: {len(times)} rows; expected {expected_count}')
    out=[]
    count=Counter()
    for t in times:
        a,b=gen[t],price[t]
        if a['source_year']!=str(source_year) or b['source_year']!=str(source_year):
            raise ValueError(f'Incorrect source year at {t}')
        try:
            p=float(b['day_ahead_price_eur_mwh'])
        except (TypeError,ValueError) as e:
            raise ValueError(f'Invalid price at {t}') from e
        if not math.isfinite(p):raise ValueError(f'Nonfinite price at {t}')
        raw=a['generation_mw']
        if not raw and not allow_missing_generation:
            raise ValueError(f'Missing generation at {t}')
        if raw:
            try:
                g=float(raw)
            except ValueError as e:raise ValueError(f'Invalid generation at {t}') from e
            if not math.isfinite(g) or g<0:raise ValueError(f'Invalid generation at {t}')
        if minutes==15:
            quality=a.get('value_status','unlabelled')
            record={'zone':'FR','technology':a.get('technology','Wind Onshore'),'timestamp_utc':t,
                    'generation_mw':raw,'day_ahead_price_eur_mwh':b['day_ahead_price_eur_mwh'],
                    'generation_value_status':quality,
                    'generation_source_url':a.get('generation_source_url',''),
                    'price_source_url':b.get('price_source_url',''),'source_year':str(source_year)}
        else:
            quality=a.get('quality_flag','unlabelled')
            record={'zone':'FR','technology':a.get('technology','Wind Onshore'),'timestamp_utc':t,
                    'generation_mw':raw,'day_ahead_price_eur_mwh':b['day_ahead_price_eur_mwh'],
                    'generation_data_quality':quality,
                    'generation_observed_quarters':a.get('observed_quarters',''),
                    'generation_interpolated_quarters':a.get('interpolated_quarters',''),
                    'generation_source_url':a.get('generation_source_url',''),
                    'price_source_url':b.get('price_source_url',''),'source_year':str(source_year)}
        count[quality]+=1
        count['missing_generation']+=not bool(raw)
        count['negative_price']+=p<0
        out.append(record)
    write_csv(output_path,QUARTER_COLS if minutes==15 else HOUR_COLS,out)
    report={
        'area':'BZN|FR', 'normalized_zone':'FR', 'year':source_year,
        'resolution_minutes':minutes, 'price_source_sequence':'Without Sequence',
        'record_count':len(out),'utc_start':times[0],'utc_end_exclusive':(parsed[-1]+step).strftime('%Y-%m-%dT%H:%M:%SZ'),
        'generation_missing_count':count['missing_generation'],
        'negative_price_records':count['negative_price'],
        'generation_quality_counts':{k:v for k,v in count.items() if k not in ('missing_generation','negative_price')},
        'missing_generation_policy':'flag_only_no_interpolation',
        'generation_input':Path(generation_path).name,'generation_input_sha256':digest(generation_path),
        'price_input':Path(price_path).name,'price_input_sha256':digest(price_path),
        'output':Path(output_path).name,'output_sha256':digest(output_path),
        'limitations':['Observed generation is aggregate zone output, not a PPA plant meter.',
                       'Data alignment alone does not demonstrate RFNBO additionality or geographical compliance.',
                       'Hourly mean prices cannot replace native 15-minute prices for all eligibility exceptions.']}
    Path(report_path).parent.mkdir(parents=True,exist_ok=True)
    Path(report_path).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return report


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--generation',required=True);ap.add_argument('--prices',required=True)
    ap.add_argument('--output',required=True);ap.add_argument('--report',required=True)
    ap.add_argument('--minutes',type=int,choices=(15,60),default=60)
    ap.add_argument('--source-year',type=int,default=2025)
    args=ap.parse_args()
    r=join(args.generation,args.prices,args.output,args.report,args.minutes,args.source_year)
    print(f"PASS: FR 2025 {r['record_count']:,} matched {args.minutes}-min records; missing generation {r['generation_missing_count']}")

if __name__=='__main__':main()
