"""France Wind Onshore 2025: check research data integrity and ENTSO-E provenance."""
import csv
import datetime as dt
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'src'))
from normalize_entsoe_generation import transform

DATA = ROOT/'data_empirical_input'
HOURLY = DATA/'entsoe_generation_FR_wind_onshore_2025_hourly_unfilled.csv'
QUARTERS = DATA/'entsoe_generation_FR_wind_onshore_2025_15min_utc.csv'
QUALITY = DATA/'entsoe_generation_FR_wind_onshore_2025_quality.json'

class FranceAnnualDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.quality = json.loads(QUALITY.read_text(encoding='utf-8'))
        with HOURLY.open(newline='', encoding='utf-8') as f:
            cls.hours=list(csv.DictReader(f))
        with QUARTERS.open(newline='', encoding='utf-8') as f:
            cls.quarters=list(csv.DictReader(f))

    def test_fr_zone_normalized(self):
        self.assertEqual(self.quality['area'],'France (FR)')
        self.assertEqual(self.quality['zone'],'FR')
        self.assertEqual({x['zone'] for x in self.hours},{'FR'})

    def test_full_2025_hour_coverage(self):
        self.assertTrue(self.quality['full_calendar_year_local'])
        self.assertEqual(len(self.hours),8760)
        origin=dt.datetime.fromisoformat('2024-12-31T23:00:00+00:00')
        for i,row in enumerate(self.hours):
            expected=(origin+dt.timedelta(hours=i)).strftime('%Y-%m-%dT%H:%M:%SZ')
            self.assertEqual(row['timestamp_utc'],expected)
        self.assertEqual(self.quality['end_utc_exclusive'],'2025-12-31T23:00:00Z')

    def test_quarter_hour_coverage(self):
        self.assertEqual(len(self.quarters),35040)
        self.assertEqual(len(set(x['timestamp_utc'] for x in self.quarters)),35040)
        origin=dt.datetime.fromisoformat('2024-12-31T23:00:00+00:00')
        for i,row in enumerate(self.quarters):
            expected=(origin+dt.timedelta(minutes=15*i)).strftime('%Y-%m-%dT%H:%M:%SZ')
            self.assertEqual(row['timestamp_utc'],expected)

    def test_missing_records_are_not_imputed(self):
        self.assertEqual(self.quality['missing_15min_count'],31)
        self.assertEqual(sum(x['value_status']=='missing' for x in self.quarters),31)
        self.assertEqual(sum(x['value_status']=='observed' for x in self.quarters),35009)
        self.assertFalse(any(x['value_status']=='interpolated' for x in self.quarters))
        self.assertTrue(all(x['generation_mw']=='' for x in self.quarters if x['value_status']=='missing'))

    def test_incomplete_hours_have_blank_values(self):
        self.assertEqual(sum(x['quality_flag']=='incomplete' for x in self.hours),10)
        self.assertEqual(sum(x['quality_flag']=='observed' for x in self.hours),8750)
        self.assertTrue(all(x['generation_mw']=='' for x in self.hours if x['quality_flag']=='incomplete'))
        self.assertTrue(all(x['generation_mw']!='' for x in self.hours if x['quality_flag']=='observed'))

    def test_dst_transition_checks(self):
        self.assertTrue(self.quality['spring_transition_checked'])
        self.assertTrue(self.quality['autumn_transition_checked'])

    def test_data_sha256(self):
        h=lambda path: hashlib.sha256(path.read_bytes()).hexdigest()
        self.assertEqual(h(HOURLY),self.quality['hours_sha256'])
        self.assertEqual(h(QUARTERS),self.quality['quarters_sha256'])

    def test_fr_export_area_label_supported_by_converter(self):
        with tempfile.TemporaryDirectory() as temp:
            folder=Path(temp)
            src=folder/'sample.csv'
            with src.open('w',newline='',encoding='utf-8') as f:
                w=csv.DictWriter(f,fieldnames=['MTU (CET/CEST)','Area','Production Type','Generation (MW)'])
                w.writeheader()
                for minute in (0,15,30,45):
                    a=dt.datetime(2025,1,1,0,minute)
                    b=a+dt.timedelta(minutes=15)
                    w.writerow({'MTU (CET/CEST)':f'{a:%d/%m/%Y %H:%M:%S} - {b:%d/%m/%Y %H:%M:%S}',
                                'Area':'France (FR)','Production Type':'Wind Onshore','Generation (MW)':100+minute})
            report=transform(src,folder/'q.csv',folder/'h.csv',folder/'r.json',area='France (FR)',missing_policy='reject')
            self.assertEqual(report['zone'],'FR')
            self.assertEqual(report['normalized_hourly_records'],1)
            with (folder/'h.csv').open(newline='') as f: row=next(csv.DictReader(f))
            self.assertAlmostEqual(float(row['generation_mw']),(100+115+130+145)/4)

if __name__=='__main__':unittest.main()
