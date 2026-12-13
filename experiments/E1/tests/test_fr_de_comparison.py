import csv,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from compare_fr_de_prices import compare

class CrossZoneTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup);self.root=Path(tmp.name)
    def write(self,name,zone,stamp,price):
        p=self.root/name
        with p.open('w',newline='') as f:
            w=csv.DictWriter(f,fieldnames=['zone','timestamp_utc','day_ahead_price_eur_mwh'])
            w.writeheader();w.writerow({'zone':zone,'timestamp_utc':stamp,'day_ahead_price_eur_mwh':price})
        return p
    def test_valid_one_hour_comparison(self):
        a=self.write('fr.csv','FR','2024-12-31T23:00:00Z','12')
        b=self.write('de.csv','DE_LU','2024-12-31T23:00:00Z','10')
        r=compare(a,b,self.root/'out.csv',self.root/'report.json',False)
        self.assertEqual(r['price_comparison_counts']['FR_higher'],1)
    def test_utc_mismatch_rejected(self):
        a=self.write('fr.csv','FR','2024-12-31T23:00:00Z','12')
        b=self.write('de.csv','DE_LU','2025-01-01T00:00:00Z','10')
        with self.assertRaisesRegex(ValueError,'UTC timestamp mismatch'):
            compare(a,b,self.root/'out.csv',self.root/'report.json',False)
    def test_zone_mismatch_rejected(self):
        a=self.write('fr.csv','DE_LU','2024-12-31T23:00:00Z','12')
        b=self.write('de.csv','DE_LU','2024-12-31T23:00:00Z','10')
        with self.assertRaisesRegex(ValueError,'Unexpected zone'):
            compare(a,b,self.root/'out.csv',self.root/'report.json',False)

if __name__=='__main__':unittest.main()
