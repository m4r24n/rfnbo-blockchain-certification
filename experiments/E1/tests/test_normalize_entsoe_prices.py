import csv
import datetime as dt
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from normalize_entsoe_prices import normalize,parse_interval,local_to_utc


class PriceNormalizationTests(unittest.TestCase):
    def test_parse_spring_crossing_labels(self):
        s,e=parse_interval('30/03/2025 01:45:00 (CET) - 30/03/2025 03:00:00 (CEST)')
        self.assertEqual(s[1],'CET')
        self.assertEqual(e[1],'CEST')

    def test_dst_spring_forward(self):
        from collections import Counter
        wall=dt.datetime(2025,3,30,1,45)
        self.assertEqual(local_to_utc(wall,'CET',Counter()).isoformat(),'2025-03-30T00:45:00+00:00')

    def test_dst_fall_repeated_local_time(self):
        from collections import Counter
        seen=Counter()
        wall=dt.datetime(2025,10,26,2,0)
        a=local_to_utc(wall,'CEST',seen)
        b=local_to_utc(wall,'CET',seen)
        self.assertEqual((b-a).total_seconds(),3600)
        self.assertEqual(a.isoformat(),'2025-10-26T00:00:00+00:00')
        self.assertEqual(b.isoformat(),'2025-10-26T01:00:00+00:00')

    def test_negative_price_is_allowed_and_sequence_2_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            source=tmp/'price.csv'
            with source.open('w',newline='') as f:
                wr=csv.DictWriter(f,fieldnames=['MTU (CET/CEST)','Area','Sequence','Day-ahead Price (EUR/MWh)'])
                wr.writeheader()
                for i,v in enumerate((-2,4,6,8)):
                    start=dt.datetime(2025,1,1,0,i*15)
                    end=start+dt.timedelta(minutes=15)
                    interval=f"{start:%d/%m/%Y %H:%M:%S} - {end:%d/%m/%Y %H:%M:%S}"
                    wr.writerow({'MTU (CET/CEST)':interval,'Area':'BZN|DE-LU','Sequence':'Sequence 1','Day-ahead Price (EUR/MWh)':v})
                    wr.writerow({'MTU (CET/CEST)':interval,'Area':'BZN|DE-LU','Sequence':'Sequence 2','Day-ahead Price (EUR/MWh)':999})
            report=normalize(source,tmp/'q.csv',tmp/'h.csv',tmp/'rep.json')
            self.assertEqual(report['selected_quarter_hour_records'],4)
            self.assertEqual(report['negative_quarter_hours'],1)
            self.assertEqual(report['hours_with_differing_15m_prices'],1)
            with (tmp/'h.csv').open() as f: rows=list(csv.DictReader(f))
            self.assertEqual(len(rows),1)
            self.assertAlmostEqual(float(rows[0]['day_ahead_price_eur_mwh']),4)
            self.assertEqual(rows[0]['timestamp_utc'],'2024-12-31T23:00:00Z')

    def test_gap_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            p=tmp/'g.csv'
            p.write_text('"MTU (CET/CEST)",Area,Sequence,Day-ahead Price (EUR/MWh)\n'
                '"01/01/2025 00:00:00 - 01/01/2025 00:15:00",BZN|DE-LU,Sequence 1,2\n'
                '"01/01/2025 00:30:00 - 01/01/2025 00:45:00",BZN|DE-LU,Sequence 1,2\n')
            with self.assertRaisesRegex(ValueError,'Missing quarter'):
                normalize(p,tmp/'q.csv',tmp/'h.csv',tmp/'r.json')

    def test_duplicate_quarter_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp=Path(tmp)
            p=tmp/'g.csv'
            p.write_text('"MTU (CET/CEST)",Area,Sequence,Day-ahead Price (EUR/MWh)\n'
                '"01/01/2025 00:00:00 - 01/01/2025 00:15:00",BZN|DE-LU,Sequence 1,2\n'
                '"01/01/2025 00:00:00 - 01/01/2025 00:15:00",BZN|DE-LU,Sequence 1,2\n')
            with self.assertRaisesRegex(ValueError,'Duplicate local'):
                normalize(p,tmp/'q.csv',tmp/'h.csv',tmp/'r.json')

    def test_nonexistent_spring_time_rejected(self):
        from collections import Counter
        with self.assertRaisesRegex(ValueError,'Nonexistent'):
            local_to_utc(dt.datetime(2025,3,30,2,15),None,Counter())


if __name__=='__main__':unittest.main()
