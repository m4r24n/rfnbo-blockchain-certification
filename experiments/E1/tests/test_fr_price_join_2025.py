"""Regression tests for France Energy Prices without auction sequence and UTC joins."""
import csv
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path
from collections import Counter
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from normalize_entsoe_prices import normalize,local_to_utc
from join_entsoe_fr_full_year import join

class FrancePriceTests(unittest.TestCase):
    def setUp(self):
        ctx=tempfile.TemporaryDirectory();self.addCleanup(ctx.cleanup);self.root=Path(ctx.name)
    def write(self,name,rows):
        path=self.root/name
        with path.open('w',encoding='utf-8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
        return path
    def gen_and_price(self):
        g=[];p=[]
        for i in range(4):
            t=dt.datetime(2024,12,31,23,0,tzinfo=dt.timezone.utc)+dt.timedelta(minutes=15*i)
            stamp=t.strftime('%Y-%m-%dT%H:%M:%SZ')
            g.append({'zone':'FR','technology':'Wind Onshore','timestamp_utc':stamp,
                      'generation_mw':'5' if i!=1 else '',
                      'value_status':'observed' if i!=1 else 'missing',
                      'source_year':'2025'})
            p.append({'zone':'FR','timestamp_utc':stamp,
                      'day_ahead_price_eur_mwh':str(-2+i),
                      'source_sequence':'Without Sequence', 'source_year':'2025'})
        return g,p
    def price_export(self):
        rows=[]
        for i,v in enumerate((-2.0,0.0,4.0,10.0)):
            a=dt.datetime(2025,1,1,0,15*i)
            b=a+dt.timedelta(minutes=15)
            rows.append({'MTU (CET/CEST)':f'{a:%d/%m/%Y %H:%M:%S} - {b:%d/%m/%Y %H:%M:%S}',
                         'Area':'BZN|FR','Sequence':'Without Sequence',
                         'Day-ahead Price (EUR/MWh)':str(v)})
        return rows
    def test_fr_price_without_sequence_kept(self):
        path=self.write('price.csv',self.price_export())
        result=normalize(path,self.root/'pq.csv',self.root/'ph.csv',self.root/'pr.json',area='BZN|FR',sequence='Without Sequence')
        self.assertEqual(result['selected_quarter_hour_records'],4)
        self.assertEqual(result['hourly_records'],1)
        with (self.root/'ph.csv').open() as f: hour=list(csv.DictReader(f))[0]
        self.assertEqual(hour['zone'],'FR')
        self.assertAlmostEqual(float(hour['day_ahead_price_eur_mwh']),3)
    def test_wrong_sequence_does_not_fallback(self):
        path=self.write('prices.csv',self.price_export())
        with self.assertRaisesRegex(ValueError,'No prices'):
            normalize(path,self.root/'pq.csv',self.root/'ph.csv',self.root/'pr.json',area='BZN|FR',sequence='Sequence 1')
    def test_fr_fall_dst_explicit_fold(self):
        s=Counter();local=dt.datetime(2025,10,26,2,15)
        a=local_to_utc(local,'CEST',s);b=local_to_utc(local,'CET',s)
        self.assertEqual((b-a).total_seconds(),3600)
    def test_fr_join_preserves_missing_and_negative_price(self):
        g,p=self.gen_and_price();gp=self.write('g.csv',g);pp=self.write('p.csv',p)
        r=join(gp,pp,self.root/'o.csv',self.root/'q.json',minutes=15,require_full_year=False)
        self.assertEqual(r['record_count'],4)
        self.assertEqual(r['generation_missing_count'],1)
        self.assertEqual(r['negative_price_records'],2)
        with (self.root/'o.csv').open() as f:rows=list(csv.DictReader(f))
        self.assertEqual({row['zone'] for row in rows},{'FR'})
        self.assertEqual(rows[1]['generation_mw'],'')
        self.assertEqual(rows[1]['generation_value_status'],'missing')
    def test_missing_generation_strict_policy(self):
        g,p=self.gen_and_price();gp=self.write('g.csv',g);pp=self.write('p.csv',p)
        with self.assertRaisesRegex(ValueError,'Missing generation'):
            join(gp,pp,self.root/'o.csv',self.root/'q.json',minutes=15,require_full_year=False,allow_missing_generation=False)
    def test_fr_join_mismatched_zone_rejected(self):
        g,p=self.gen_and_price();g[1]['zone']='DE_LU'
        gp=self.write('g.csv',g);pp=self.write('p.csv',p)
        with self.assertRaisesRegex(ValueError,'Unexpected generation zone'):
            join(gp,pp,self.root/'o.csv',self.root/'q.json',minutes=15,require_full_year=False)
    def test_fr_join_timestamp_difference_rejected(self):
        g,p=self.gen_and_price();p[-1]['timestamp_utc']='2025-01-01T00:00:00Z'
        gp=self.write('g.csv',g);pp=self.write('p.csv',p)
        with self.assertRaisesRegex(ValueError,'Timestamp mismatch'):
            join(gp,pp,self.root/'o.csv',self.root/'q.json',minutes=15,require_full_year=False)
    def test_fr_join_duplicate_rejected(self):
        g,p=self.gen_and_price();gp=self.write('g.csv',g+[g[0]]);pp=self.write('p.csv',p)
        with self.assertRaisesRegex(ValueError,'Duplicate generation timestamp'):
            join(gp,pp,self.root/'o.csv',self.root/'q.json',minutes=15,require_full_year=False)
    def test_source_year_mismatch_rejected(self):
        g,p=self.gen_and_price();p[0]['source_year']='2024'
        gp=self.write('g.csv',g);pp=self.write('p.csv',p)
        with self.assertRaisesRegex(ValueError,'Incorrect source year'):
            join(gp,pp,self.root/'o.csv',self.root/'q.json',minutes=15,require_full_year=False)
    def test_incomplete_year_rejected(self):
        g,p=self.gen_and_price();gp=self.write('g.csv',g);pp=self.write('p.csv',p)
        with self.assertRaisesRegex(ValueError,'Incomplete source-year coverage'):
            join(gp,pp,self.root/'o.csv',self.root/'q.json',minutes=15)

if __name__=='__main__':unittest.main()
