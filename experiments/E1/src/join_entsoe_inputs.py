#!/usr/bin/env python3
"""Join separately exported actual generation and actual day-ahead zone prices.
The *input CSVs must be normalized* from the ENTSO-E exports to the documented schema.
No network access and no credential handling. Reject gaps instead of imputing prices.
"""
import argparse, csv
from pathlib import Path
from collections import defaultdict
from generate_dataset_v2 import read_csv,write_csv,utc,iso

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--generation',required=True);p.add_argument('--prices',required=True);p.add_argument('--output',required=True)
    a=p.parse_args()
    gens=read_csv(a.generation);prices=read_csv(a.prices)
    req_g={'zone','technology','timestamp_utc','generation_mw','generation_source_url','source_year'}
    req_p={'zone','timestamp_utc','day_ahead_price_eur_mwh','price_source_url','source_year'}
    if not gens or not req_g.issubset(gens[0]):raise ValueError(f'Generation CSV must have {req_g}')
    if not prices or not req_p.issubset(prices[0]):raise ValueError(f'Price CSV must have {req_p}')
    by_price={}
    for r in prices:
        k=r['zone'],iso(utc(r['timestamp_utc']))
        if k in by_price:raise ValueError(f'Duplicate market price: {k}')
        by_price[k]=r
    out=[]
    for g in gens:
        k=g['zone'],iso(utc(g['timestamp_utc']))
        if k not in by_price:raise ValueError(f'Missing matching zone price: {k}')
        r=by_price[k]
        if r['source_year']!=g['source_year']:raise ValueError(f'Mixed source years at {k}')
        out.append({'zone':g['zone'],'technology':g['technology'],'timestamp_utc':k[1],
          'generation_mw':g['generation_mw'],'day_ahead_price_eur_mwh':r['day_ahead_price_eur_mwh'],
          'generation_source_url':g['generation_source_url'],'price_source_url':r['price_source_url'],
          'source_year':g['source_year']})
    write_csv(Path(a.output),out)
    print('Joined',len(out),'actual generation/price records; all prices have same-zone UTC matches')
