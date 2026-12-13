"""Annual alignment tests. Tiny synthetic year is not sufficient to pass coverage check."""
import csv
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from join_entsoe_full_year import join

class JoinTest(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory();self.addCleanup(t.cleanup);self.root=Path(t.name)
        self.g=self.root/'generation.csv';self.p=self.root/'price.csv';self.o=self.root/'joined.csv'
    def write(self,path,rows):
        with path.open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    def records(self):
        g={'zone':'DE_LU','technology':'Wind Onshore','timestamp_utc':'2024-12-31T23:00:00Z',
           'generation_mw':'5.000000','generation_source_url':'url','source_year':'2025',
           'quality_flag':'observed','observed_quarters':'4','interpolated_quarters':'0'}
        p={'zone':'DE_LU','timestamp_utc':'2024-12-31T23:00:00Z',
           'day_ahead_price_eur_mwh':'-2.0000','price_source_url':'url','source_year':'2025'}
        return [g],[p]
    def test_insufficient_year_rejected(self):
        g,p=self.records();self.write(self.g,g);self.write(self.p,p)
        with self.assertRaisesRegex(ValueError,'Unexpected year coverage'):
            join(self.g,self.p,self.o,60)
    def test_timestamp_mismatch_detected(self):
        g,p=self.records();p[0]['timestamp_utc']='2025-01-01T00:00:00Z'
        self.write(self.g,g);self.write(self.p,p)
        with self.assertRaisesRegex(ValueError,'Timestamp mismatch'):
            join(self.g,self.p,self.o,60)
    def test_duplicate_timestamp_detected(self):
        g,p=self.records();self.write(self.g,g+g);self.write(self.p,p)
        with self.assertRaisesRegex(ValueError,'Duplicate generation timestamp'):
            join(self.g,self.p,self.o,60)
    def test_wrong_zone_detected(self):
        g,p=self.records();g[0]['zone']='FR'
        self.write(self.g,g);self.write(self.p,p)
        with self.assertRaisesRegex(ValueError,'Unexpected generation zone'):
            join(self.g,self.p,self.o,60)

if __name__=='__main__':unittest.main()
