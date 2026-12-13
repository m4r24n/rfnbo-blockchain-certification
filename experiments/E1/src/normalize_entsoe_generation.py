#!/usr/bin/env python3
"""Normalize ENTSO-E generation quarter-hour CSV (plain or ZIP) to UTC.

Handles labeled CET/CEST local intervals, including the spring skipped hour
and autumn repeated hour, rejects missing/duplicated samples, and produces
both original-resolution UTC and hourly-mean MW data with provenance hashes.
Requires Python >=3.9; standard library only. Does not modify source files.
"""
from __future__ import annotations
import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import io
import json
import math
import re
import statistics
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from zoneinfo import ZoneInfo

UTC = dt.timezone.utc
BERLIN = ZoneInfo('Europe/Berlin')
TIME_COL = 'MTU (CET/CEST)'
AREA_COL = 'Area'
TYPE_COL = 'Production Type'
MW_COL = 'Generation (MW)'
DATE_RE = re.compile(r'(\d{2}/\d{2}/\d{4} \d{2}:\d{2}:\d{2})(?:\s*\((CET|CEST)\))?')
SOURCE_URL = 'https://transparency.entsoe.eu/generation/r2/actualGenerationPerProductionType/show'
QUARTER_COLUMNS = ['zone','technology','timestamp_utc','generation_mw','generation_source_url','source_year','value_status']
HOUR_COLUMNS = ['zone','technology','timestamp_utc','generation_mw','generation_source_url','source_year','observed_quarters','interpolated_quarters','quality_flag']


def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def digest_zip_member(path,member):
    h=hashlib.sha256()
    with zipfile.ZipFile(path) as z, z.open(member) as f:
        for block in iter(lambda:f.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()


def parse_interval(text):
    matches=list(DATE_RE.finditer(text))
    if len(matches)!=2:
        raise ValueError(f'Unexpected MTU interval {text!r}')
    if text[matches[0].end():matches[1].start()].strip()!='-':
        raise ValueError(f'Unexpected MTU separator in {text!r}')
    def stamp(match):
        return dt.datetime.strptime(match.group(1),'%d/%m/%Y %H:%M:%S'),match.group(2)
    return stamp(matches[0]),stamp(matches[1])


def local_start_to_utc(local,label,seen):
    choices=[]
    for fold in (0,1):
        aware=local.replace(tzinfo=BERLIN,fold=fold)
        utc=aware.astimezone(UTC)
        back=utc.astimezone(BERLIN)
        if back.replace(tzinfo=None)==local and (label is None or back.tzname()==label) and utc not in choices:
            choices.append(utc)
    choices.sort()
    if not choices:
        raise ValueError(f'Invalid local CET/CEST timestamp or label: {local} {label}')
    if label is None:
        idx=seen[local]
        if idx>=len(choices):
            raise ValueError(f'Duplicate timestamp outside legitimate DST fold: {local}')
        result=choices[idx]
    else:
        if len(choices)!=1:
            raise ValueError(f'Ambiguous labeled timestamp: {local} {label}')
        result=choices[0]
    seen[local]+=1
    if seen[local]>2:
        raise ValueError(f'Too many occurrences of local timestamp: {local}')
    return result


@contextlib.contextmanager
def open_csv(path):
    path=Path(path)
    if path.suffix.lower()=='.zip':
        with zipfile.ZipFile(path) as z:
            members=[n for n in z.namelist() if n.lower().endswith('.csv') and not n.startswith('__MACOSX/')]
            if len(members)!=1:
                raise ValueError(f'Expected exactly one CSV in ZIP; found {members}')
            with z.open(members[0]) as b, io.TextIOWrapper(b,encoding='utf-8-sig',newline='') as f:
                yield f,members[0]
    else:
        with path.open('r',encoding='utf-8-sig',newline='') as f:
            yield f,path.name


def write_csv(path,columns,rows):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with path.open('w',encoding='utf-8',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=columns,lineterminator='\n');writer.writeheader();writer.writerows(rows)


def transform(input_path,quarter_output,hour_output,report_output,area='BZN|DE-LU',technology='Wind Onshore',source_year=2025,missing_policy='reject'):
    if missing_policy not in ('reject','flag','interpolate'):
        raise ValueError('Unsupported missing policy')
    input_path=Path(input_path)
    count=Counter();seen=Counter();values={};previous=None;missing=[]
    with open_csv(input_path) as (stream,source_member):
        reader=csv.DictReader(stream)
        required={TIME_COL,AREA_COL,TYPE_COL,MW_COL}
        if not required.issubset(reader.fieldnames or []):
            raise ValueError(f'Missing required columns: {required-set(reader.fieldnames or [])}')
        for lineno,row in enumerate(reader,start=2):
            count['export_rows']+=1
            if row[AREA_COL].strip()!=area or row[TYPE_COL].strip()!=technology:
                continue
            count['selected_rows']+=1
            (local_start,start_tag),(local_end,end_tag)=parse_interval(row[TIME_COL])
            if local_start.year!=source_year:
                raise ValueError(f'Unexpected local year at row {lineno}: {local_start.year}')
            start=local_start_to_utc(local_start,start_tag,seen)
            if start.minute not in (0,15,30,45) or start.second:
                raise ValueError(f'Invalid quarter-hour start at row {lineno}')
            expected_end_local=(start+dt.timedelta(minutes=15)).astimezone(BERLIN)
            if expected_end_local.replace(tzinfo=None)!=local_end or (end_tag and end_tag!=expected_end_local.tzname()):
                raise ValueError(f'Invalid quarter-hour end at row {lineno}: {row[TIME_COL]}')
            if previous is not None and start-previous !=dt.timedelta(minutes=15):
                raise ValueError(f'GAP or duplicate in ordered source at row {lineno}: {previous} -> {start}')
            previous=start
            v=row[MW_COL].strip()
            if v.upper() in ('N/A','N/E',''):
                mw=None
                missing.append({'local_interval':row[TIME_COL], 'timestamp_utc':start.strftime('%Y-%m-%dT%H:%M:%SZ'), 'line_number':lineno})
            else:
                try:mw=float(v)
                except ValueError as exc:raise ValueError(f'Non-numeric generation at row {lineno}: {v!r}') from exc
                if not math.isfinite(mw) or mw<0:
                    raise ValueError(f'Invalid (negative or nonfinite) generation at row {lineno}: {v!r}')
            if start in values:raise ValueError(f'Duplicate UTC quarter-hour {start}')
            values[start]=mw
    if not values:raise ValueError(f'No data for {technology} in {area}')
    times=sorted(values)
    if missing_policy=='reject' and missing:
        raise ValueError(f'Missing selected generation measurements: {missing[:5]}')
    interpolation=[]
    if missing_policy=='interpolate':
        # Deterministic isolated-gap interpolation, never silently filled; source status recorded.
        for t in times:
            if values[t] is None:
                previous_value=values.get(t-dt.timedelta(minutes=15))
                next_value=values.get(t+dt.timedelta(minutes=15))
                if previous_value is None or next_value is None:
                    raise ValueError(f'Cannot interpolate consecutive/edge missing quarters: {t}')
                values[t]=(previous_value+next_value)/2
                interpolation.append({'timestamp_utc':t.strftime('%Y-%m-%dT%H:%M:%SZ'),
                                      'method':'linear adjacent-quarter midpoint',
                                      'estimated_mw':values[t], 'left_mw':previous_value,'right_mw':next_value})
    expected_start=dt.datetime(source_year,1,1,tzinfo=BERLIN).astimezone(UTC)
    expected_end=dt.datetime(source_year+1,1,1,tzinfo=BERLIN).astimezone(UTC)
    full_year=times[0]==expected_start and times[-1]+dt.timedelta(minutes=15)==expected_end
    hours=defaultdict(dict)
    for timestamp,val in values.items():hours[timestamp.replace(minute=0)][timestamp.minute]=val
    if any(set(slots)!={0,15,30,45} for slots in hours.values()):
        raise ValueError('Found incomplete UTC hour')
    zone={'France (FR)': 'FR', 'BZN|FR': 'FR', 'BZN|DE-LU': 'DE_LU'}.get(area,area.removeprefix('BZN|').replace('-','_'))
    fmt=lambda d:d.strftime('%Y-%m-%dT%H:%M:%SZ')
    missing_set={dt.datetime.strptime(r['timestamp_utc'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=UTC) for r in missing}
    interpolated_set={dt.datetime.strptime(r['timestamp_utc'],'%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=UTC) for r in interpolation}
    quarter_rows=[{'zone':zone,'technology':technology,'timestamp_utc':fmt(t),
                   'generation_mw':f'{values[t]:.6f}' if values[t] is not None else '',
                   'generation_source_url':SOURCE_URL,'source_year':str(source_year),
                   'value_status':'interpolated' if t in interpolated_set else ('missing' if t in missing_set else 'observed')} for t in times]
    hour_rows=[]
    for t in sorted(hours):
        slots=hours[t]
        good=[slots[minute] for minute in (0,15,30,45) if slots[minute] is not None]
        affected=sum(t.replace(minute=minute) in missing_set for minute in (0,15,30,45))
        imputed=sum(t.replace(minute=minute) in interpolated_set for minute in (0,15,30,45))
        mean=statistics.mean(good) if len(good)==4 else None
        hour_rows.append({'zone':zone,'technology':technology,'timestamp_utc':fmt(t),
                          'generation_mw':f'{mean:.6f}' if mean is not None else '',
                          'generation_source_url':SOURCE_URL,'source_year':str(source_year),
                          'observed_quarters':str(4-affected),'interpolated_quarters':str(imputed),
                          'quality_flag':'interpolated' if imputed else ('incomplete' if affected else 'observed')})
    write_csv(quarter_output,QUARTER_COLUMNS,quarter_rows)
    write_csv(hour_output,HOUR_COLUMNS,hour_rows)
    valid_hourly_mw=[float(r['generation_mw']) for r in hour_rows if r['generation_mw']]
    report={
        'dataset':'ENTSO-E Actual Generation per Production Type [16.1.B&C]',
        'source_url':SOURCE_URL,'area':area,'zone':zone,'production_type':technology,'source_year':source_year,
        'source_file':input_path.name,'source_file_sha256':digest(input_path),
        'source_embedded_csv':source_member,
        'source_embedded_csv_sha256':digest_zip_member(input_path,source_member) if input_path.suffix.lower()=='.zip' else digest(input_path),
        'export_rows':count['export_rows'],'selected_15min_readings':len(values),
        'normalized_hourly_records':len(hour_rows),
        'start_utc':fmt(times[0]),'end_utc_exclusive':fmt(times[-1]+dt.timedelta(minutes=15)),
        'full_calendar_year_local':full_year,
        'missing_policy':missing_policy,'missing_15min_count':len(missing),
        'missing_original_records':missing,'interpolation_records':interpolation,
        'hourly_incomplete_count':sum(r['quality_flag']=='incomplete' for r in hour_rows),
        'hourly_complete_count':len(valid_hourly_mw),
        'hourly_interpolated_count':sum(r['quality_flag']=='interpolated' for r in hour_rows),
        'spring_transition_checked':any(d.month==3 and d.day in range(25,32) for d in times),
        'autumn_transition_checked':any(d.month==10 and d.day in range(25,32) for d in times),
        'mean_hourly_generation_mw':statistics.mean(valid_hourly_mw) if valid_hourly_mw else None,
        'minimum_hourly_generation_mw':min(valid_hourly_mw) if valid_hourly_mw else None,
        'maximum_hourly_generation_mw':max(valid_hourly_mw) if valid_hourly_mw else None,
        'total_generated_energy_mwh':sum(valid_hourly_mw),
        'quarters_file':Path(quarter_output).name,'quarters_sha256':digest(quarter_output),
        'hours_file':Path(hour_output).name,'hours_sha256':digest(hour_output),
        'checks':['missing source measurements explicitly counted/flagged', 'no negative/nonfinite numeric measurements','CET/CEST labels parsed and validated',
                  'ordered contiguous 15-minute UTC coverage','unique UTC timepoints','four quarters per UTC hour'],
        'limitations':['Bidding-zone-wide Wind Onshore generation, not plant-level PPA metering.',
                       'To model supply per plant, derive synthetic plant-sized profiles with stated scaling assumptions.',
                       'Generation measurements alone cannot establish RFNBO regulatory compliance.'],
    }
    Path(report_output).parent.mkdir(parents=True,exist_ok=True)
    Path(report_output).write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input',required=True,help='Original ENTSO-E CSV or .csv.zip')
    parser.add_argument('--quarters',required=True)
    parser.add_argument('--hours',required=True)
    parser.add_argument('--report',required=True)
    parser.add_argument('--area',default='BZN|DE-LU')
    parser.add_argument('--technology',default='Wind Onshore')
    parser.add_argument('--source-year',type=int,default=2025)
    parser.add_argument('--missing-policy',choices=('reject','flag','interpolate'),default='reject',
                        help='reject (default), flag (blank affected hour), or interpolate isolated missing quarter explicitly')
    a=parser.parse_args()
    r=transform(a.input,a.quarters,a.hours,a.report,a.area,a.technology,a.source_year,a.missing_policy)
    print(f"PASS: {r['selected_15min_readings']:,} quarters -> {r['normalized_hourly_records']:,} hourly UTC rows")
    print(f"Full-year coverage: {r['full_calendar_year_local']}; range {r['start_utc']} to {r['end_utc_exclusive']} exclusive")

if __name__=='__main__':main()
