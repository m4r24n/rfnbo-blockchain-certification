#!/usr/bin/env python3
"""Normalize ENTSO-E Energy Prices TR12.1.D (2025) CSV to UTC.

Filter by exact auction sequence label (e.g. Germany's 'Sequence 1'
or France's 'Without Sequence'); never assume all areas label identically.
Original data are quarter-hourly local CET/CEST, with explicit clock-change
labels at DST transitions. Keep quarter hours; aggregate to hourly mean solely
for alignment with the E1 hourly schema. Negative prices are valid.

Standard-library only; preserve the original downloaded CSV unchanged.
"""
import argparse
import csv
import datetime as dt
import hashlib
import json
import math
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
BERLIN = ZoneInfo('Europe/Berlin')
TIME_COL = 'MTU (CET/CEST)'
PRICE_COL = 'Day-ahead Price (EUR/MWh)'
AREA_COL = 'Area'
SEQ_COL = 'Sequence'
SOURCE_URL = 'https://transparency.entsoe.eu/'
DATE_RE = re.compile(r'(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})(?:\s*\((CET|CEST)\))?')
QUARTER_COLS = ['zone','timestamp_utc','day_ahead_price_eur_mwh','price_source_url','source_year','source_sequence']
HOUR_COLS = ['zone','timestamp_utc','day_ahead_price_eur_mwh','price_source_url','source_year']


def sha256(path):
    result=hashlib.sha256()
    with Path(path).open('rb') as h:
        for part in iter(lambda:h.read(1024*1024),b''):
            result.update(part)
    return result.hexdigest()


def parse_interval(text):
    matches=list(DATE_RE.finditer(text))
    if len(matches)!=2:
        raise ValueError(f'Cannot parse ENTSO-E interval {text!r}')
    starts=[]
    for match in matches:
        starts.append((dt.datetime.strptime(match.group(1),'%d/%m/%Y %H:%M:%S'),match.group(2)))
    return starts[0],starts[1]


def local_to_utc(local, label, seen):
    options=[]
    for fold in (0,1):
        candidate=local.replace(tzinfo=BERLIN,fold=fold)
        utc=candidate.astimezone(UTC)
        valid=(utc.astimezone(BERLIN).replace(tzinfo=None)==local)
        zname=utc.astimezone(BERLIN).tzname()
        if valid and (label is None or zname==label) and utc not in options:
            options.append(utc)
    options.sort()
    if not options:
        raise ValueError(f'Nonexistent/mislabeled CET/CEST time: {local.isoformat()} {label}')
    if label is not None:
        if len(options)!=1: raise ValueError(f'Ambiguous explicit CET/CEST: {local}')
        chosen=options[0]
    else:
        ix=seen[local]
        if ix>=len(options): raise ValueError(f'Duplicate local interval (beyond autumn DST): {local}')
        chosen=options[ix]
    seen[local]+=1
    return chosen


def write_csv(path, columns, rows):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8',newline='') as f:
        wr=csv.DictWriter(f,fieldnames=columns,lineterminator='\n')
        wr.writeheader()
        wr.writerows(rows)


def normalize(input_path,quarter_output,hour_output,report_output,
              area='BZN|DE-LU',sequence='Sequence 1',source_year=2025):
    input_path=Path(input_path)
    counts=Counter()
    quarters={}
    seen=Counter()
    with input_path.open(encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f)
        expected={TIME_COL,AREA_COL,SEQ_COL,PRICE_COL}
        if not expected.issubset(reader.fieldnames or ()):
            raise ValueError(f'Missing required price columns: {expected-set(reader.fieldnames or ())}')
        for line,r in enumerate(reader,start=2):
            counts['total_rows']+=1
            if r[AREA_COL].strip()!=area or r[SEQ_COL].strip()!=sequence:
                continue
            counts['selected_rows']+=1
            (start,stag),(end,etag)=parse_interval(r[TIME_COL])
            if start.year!=source_year:
                raise ValueError(f'Unexpected local year on line {line}: {start.year}')
            start_utc=local_to_utc(start,stag,seen)
            expected_end_local=(start_utc+dt.timedelta(minutes=15)).astimezone(BERLIN)
            if expected_end_local.replace(tzinfo=None)!=end:
                raise ValueError(f'Invalid 15-minute end time at line {line}: {r[TIME_COL]}')
            if etag and expected_end_local.tzname()!=etag:
                raise ValueError(f'End time daylight-saving label mismatch at line {line}')
            if start_utc.minute not in (0,15,30,45) or start_utc.second!=0:
                raise ValueError(f'Not quarter-hour aligned at line {line}')
            value=r[PRICE_COL].strip()
            try: price=float(value)
            except ValueError as exc: raise ValueError(f'Blank/non-numeric price at line {line}: {value!r}') from exc
            if not math.isfinite(price):raise ValueError(f'Nonfinite price at line {line}')
            if start_utc in quarters:raise ValueError(f'Duplicate UTC quarter {start_utc.isoformat()}')
            quarters[start_utc]=price
    if not quarters: raise ValueError('No prices matching selected area and sequence')
    order=sorted(quarters)
    for prev,nxt in zip(order,order[1:]):
        if nxt-prev!=dt.timedelta(minutes=15):
            raise ValueError(f'Missing quarter(s) between {prev.isoformat()} and {nxt.isoformat()}')
    hours=defaultdict(dict)
    for start in order:
        hours[start.replace(minute=0)][start.minute]=quarters[start]
    for hour,slots in hours.items():
        if set(slots)!={0,15,30,45}:
            raise ValueError(f'Incomplete hour at {hour.isoformat()}')
    zone=area.removeprefix('BZN|').replace('-','_')
    s=lambda t:t.strftime('%Y-%m-%dT%H:%M:%SZ')
    quarter_rows=[{'zone':zone,'timestamp_utc':s(t),
                   'day_ahead_price_eur_mwh':f'{quarters[t]:.4f}',
                   'price_source_url':SOURCE_URL,'source_year':str(source_year),
                   'source_sequence':sequence} for t in order]
    hour_rows=[]
    variable_hours=0
    for hour in sorted(hours):
        vals=[hours[hour][offset] for offset in (0,15,30,45)]
        if max(vals)-min(vals)>1e-9:variable_hours+=1
        hour_rows.append({'zone':zone,'timestamp_utc':s(hour),
                          'day_ahead_price_eur_mwh':f'{statistics.mean(vals):.6f}',
                          'price_source_url':SOURCE_URL,'source_year':str(source_year)})
    write_csv(quarter_output,QUARTER_COLS,quarter_rows)
    write_csv(hour_output,HOUR_COLS,hour_rows)
    report={
       'dataset':'ENTSO-E Energy Prices [TR 12.1.D]',
       'source_url':SOURCE_URL,
       'area':area,'normalized_zone':zone,
       'sequence_included':sequence,
       'sequence_excluded':'Sequence 2' if sequence=='Sequence 1' else 'not applicable; source has no named auction sequence',
       'source_year':source_year,
       'original_timezone':'Europe/Berlin (CET/CEST)',
       'normalized_timezone':'UTC',
       'selected_quarter_hour_records':len(quarters),
       'hourly_records':len(hour_rows),
       'hours_with_differing_15m_prices':variable_hours,
       'start_utc':s(order[0]),'end_utc_exclusive':s(order[-1]+dt.timedelta(minutes=15)),
       'minimum_eur_mwh':min(quarters.values()),
       'maximum_eur_mwh':max(quarters.values()),
       'negative_quarter_hours':sum(price<0 for price in quarters.values()),
       'input_file':input_path.name,'input_sha256':sha256(input_path),
       'quarter_file':Path(quarter_output).name,'quarter_sha256':sha256(quarter_output),
       'hour_file':Path(hour_output).name,'hour_sha256':sha256(hour_output),
       'source_rows_total':counts['total_rows'],
       'checks':[f'Selected exact source sequence label: {sequence}','CET/CEST DST folds resolved','15-minute intervals validated','no missing or duplicated UTC intervals','4 quarters per UTC hour','negative prices preserved'],
       'interpretation':[
         'Hourly prices are arithmetic averages of four quarter-hourly prices; original 15-minute prices are preserved.',
         'When 15-minute prices vary within an hour, the hourly average is an analytic normalization, not an official quoted hourly clearing price.',
         'Region-wide SDAC prices are not evidence of a contracted plant PPA price.',
         'If evaluating legal low-price-hour exemptions, select the correct applicable price granularity and confirm regulatory interpretation before using hourly averages.'
       ]
    }
    Path(report_output).parent.mkdir(parents=True,exist_ok=True)
    Path(report_output).write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return report


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',required=True)
    p.add_argument('--quarters',required=True)
    p.add_argument('--hours',required=True)
    p.add_argument('--report',required=True)
    p.add_argument('--area',default='BZN|DE-LU')
    p.add_argument('--sequence',default='Sequence 1')
    p.add_argument('--source-year',type=int,default=2025)
    a=p.parse_args()
    result=normalize(a.input,a.quarters,a.hours,a.report,a.area,a.sequence,a.source_year)
    print(f"PASS: {result['selected_quarter_hour_records']} quarters -> {result['hourly_records']} UTC hourly prices; {result['hours_with_differing_15m_prices']} variable-price hours")

if __name__=='__main__':main()
