#!/usr/bin/env python3
"""UTC-aligned descriptive DE-LU/FR hourly price comparison for E1 scenarios.

This output is NOT an Article 4 geographic-correlation compliance decision.
"""
import argparse,csv,datetime as dt,hashlib,json,math
from collections import Counter
from pathlib import Path
OUT_COLS=['timestamp_utc','fr_day_ahead_price_eur_mwh','de_lu_day_ahead_price_eur_mwh',
          'fr_minus_de_lu_eur_mwh','fr_generation_data_quality','de_lu_generation_data_quality']

def digest(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for b in iter(lambda:f.read(1024*1024),b''):h.update(b)
    return h.hexdigest()

def load(path,zone):
    results={}
    with open(path,'r',newline='',encoding='utf-8-sig') as f:
        for row in csv.DictReader(f):
            if row['zone']!=zone:raise ValueError(f'Unexpected zone {row["zone"]}; expected {zone}')
            stamp=row['timestamp_utc']
            if stamp in results:raise ValueError(f'Duplicate {zone} timestamp {stamp}')
            results[stamp]=row
    return results

def compare(fr_file,de_file,output_file,report_file,strict_year=True):
    fr=load(fr_file,'FR');de=load(de_file,'DE_LU')
    if fr.keys()!=de.keys():raise ValueError('Cross-zone UTC timestamp mismatch')
    times=sorted(fr)
    if not times:raise ValueError('No records')
    if strict_year:
        if len(times)!=8760 or times[0]!='2024-12-31T23:00:00Z' or times[-1]!='2025-12-31T22:00:00Z':
            raise ValueError('Unexpected 2025 year coverage')
    for a,b in zip(times,times[1:]):
        if (dt.datetime.fromisoformat(b.replace('Z','+00:00'))-dt.datetime.fromisoformat(a.replace('Z','+00:00'))).total_seconds()!=3600:
            raise ValueError('Non-contiguous hourly timestamps')
    out=[];counts=Counter()
    for t in times:
        try:pfr=float(fr[t]['day_ahead_price_eur_mwh']);pde=float(de[t]['day_ahead_price_eur_mwh'])
        except (ValueError,TypeError) as e:raise ValueError(f'Invalid price at {t}') from e
        if not math.isfinite(pfr) or not math.isfinite(pde):raise ValueError(f'Non-finite price at {t}')
        delta=round(pfr-pde,6)
        counts['FR_higher' if delta>1e-6 else 'FR_lower' if delta< -1e-6 else 'same_price']+=1
        out.append({'timestamp_utc':t,'fr_day_ahead_price_eur_mwh':f'{pfr:.6f}',
                    'de_lu_day_ahead_price_eur_mwh':f'{pde:.6f}',
                    'fr_minus_de_lu_eur_mwh':f'{delta:.6f}',
                    'fr_generation_data_quality':fr[t].get('generation_data_quality','unknown'),
                    'de_lu_generation_data_quality':de[t].get('generation_data_quality','unknown')})
    Path(output_file).parent.mkdir(parents=True,exist_ok=True)
    with open(output_file,'w',newline='',encoding='utf-8') as f:
        w=csv.DictWriter(f,fieldnames=OUT_COLS,lineterminator='\n');w.writeheader();w.writerows(out)
    report={'source_year':2025,'hours_matched':len(times),'price_comparison_counts':dict(counts),
            'fr_input_sha256':digest(fr_file),'de_lu_input_sha256':digest(de_file),
            'output_sha256':digest(output_file),
            'scope':'Descriptive observed hourly price comparisons only, NOT legal geographical-correlation classification.',
            'caution':'Hourly means can mask quarter-hour prices; legal evaluations must apply the correct zone/period and price exception criteria.'}
    Path(report_file).write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    return report

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('--fr',required=True);a.add_argument('--de',required=True)
    a.add_argument('--output',required=True);a.add_argument('--report',required=True)
    args=a.parse_args()
    result=compare(args.fr,args.de,args.output,args.report)
    print(f"PASS: {result['hours_matched']} hourly FR/DE-LU price observations matched")
