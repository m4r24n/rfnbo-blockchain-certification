#!/usr/bin/env python3
"""Data normalization tests: aggregation, gaps, invalids, DST CET/CEST."""
import csv
import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from normalize_entsoe_generation import transform

ZONE = ZoneInfo('Europe/Berlin')
UTC = dt.timezone.utc
RAW_FIELDS = ['MTU (CET/CEST)', 'Area', 'Production Type', 'Generation (MW)']

class ConverterTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.infile = self.root / 'raw.csv'
        self.quarterfile = self.root / 'quarters.csv'
        self.outfile = self.root / 'hourly.csv'
        self.report = self.root / 'report.json'

    def example_rows(self, first, num_quarters, values=None):
        rows=[]
        for i in range(num_quarters):
            a=first+dt.timedelta(minutes=15*i)
            b=a+dt.timedelta(minutes=15)
            local_a=a.astimezone(ZONE).strftime('%d/%m/%Y %H:%M:%S')
            local_b=b.astimezone(ZONE).strftime('%d/%m/%Y %H:%M:%S')
            rows.append({'MTU (CET/CEST)':f'{local_a} - {local_b}',
                         'Area':'BZN|DE-LU','Production Type':'Wind Onshore',
                         'Generation (MW)': str(values[i] if values else 10+i)})
        return rows

    def write_rows(self, rows):
        with self.infile.open('w',newline='',encoding='utf-8') as h:
            w=csv.DictWriter(h, fieldnames=RAW_FIELDS);w.writeheader();w.writerows(rows)

    def convert(self):
        return transform(self.infile,self.quarterfile,self.outfile,self.report,'BZN|DE-LU','Wind Onshore',2025)

    def test_15_minute_to_hourly_mean(self):
        rows=self.example_rows(dt.datetime(2024,12,31,23,tzinfo=UTC),8,[10,20,30,40,50,60,70,80])
        self.write_rows(rows)
        stats=self.convert()
        self.assertEqual(stats['normalized_hourly_records'],2)
        with self.outfile.open(newline='') as h: out=list(csv.DictReader(h))
        self.assertEqual(out[0]['timestamp_utc'],'2024-12-31T23:00:00Z')
        self.assertEqual(out[0]['zone'],'DE_LU')
        self.assertAlmostEqual(float(out[0]['generation_mw']),25)
        self.assertAlmostEqual(float(out[1]['generation_mw']),65)
        self.assertEqual(stats['total_generated_energy_mwh'],90)

    def test_missing_quarter_rejected(self):
        rows=self.example_rows(dt.datetime(2025,1,1,0,tzinfo=UTC),8)
        self.write_rows(rows[:2]+rows[3:])
        with self.assertRaisesRegex(ValueError,'GAP'):
            self.convert()

    def test_duplicate_quarter_rejected(self):
        rows=self.example_rows(dt.datetime(2025,1,1,0,tzinfo=UTC),8)
        self.write_rows(rows[:3]+[rows[2]]+rows[3:])
        with self.assertRaisesRegex(ValueError,'Duplicate timestamp'):
            self.convert()

    def test_nonnumeric_rejected_no_imputation(self):
        rows=self.example_rows(dt.datetime(2025,1,1,0,tzinfo=UTC),4)
        rows[1]['Generation (MW)']='garbled'
        self.write_rows(rows)
        with self.assertRaisesRegex(ValueError,'Non-numeric generation'):
            self.convert()

    def test_autumn_dst_repeated_2am(self):
        # 26 Oct 2025 CET/CEST fallback: repeated 02:00-02:45 must map to distinct UTC quarters
        rows=self.example_rows(dt.datetime(2025,10,25,23,tzinfo=UTC),24)
        self.write_rows(rows)
        stats=self.convert()
        self.assertEqual(stats['normalized_hourly_records'],6)
        self.assertEqual(stats['selected_15min_readings'],24)

    def test_spring_dst_skipped_2am(self):
        # 30 Mar 2025 spring-forward; 02:00-02:59 local does not exist
        rows=self.example_rows(dt.datetime(2025,3,29,23,tzinfo=UTC),24)
        self.write_rows(rows)
        stats=self.convert()
        self.assertEqual(stats['normalized_hourly_records'],6)

    def test_incomplete_hour_rejected(self):
        rows=self.example_rows(dt.datetime(2025,1,1,0,tzinfo=UTC),5)
        self.write_rows(rows)
        with self.assertRaisesRegex(ValueError,'Found incomplete UTC hour'):
            self.convert()

    def test_filter_only_matching_generation(self):
        rows=self.example_rows(dt.datetime(2025,1,1,0,tzinfo=UTC),4)
        rows.append({'MTU (CET/CEST)':rows[0]['MTU (CET/CEST)'],
                     'Area':'BZN|DE-LU','Production Type':'Biomass','Generation (MW)':'n/e'})
        self.write_rows(rows)
        stats=self.convert()
        self.assertEqual(stats['export_rows'],5)
        self.assertEqual(stats['selected_15min_readings'],4)


    def test_labeled_spring_transition(self):
        first=dt.datetime(2025,3,30,0,tzinfo=UTC)
        rows=self.example_rows(first,8)
        for i,row in enumerate(rows):
            a=first+dt.timedelta(minutes=15*i);b=a+dt.timedelta(minutes=15)
            row['MTU (CET/CEST)']=(f"{a.astimezone(ZONE).strftime('%d/%m/%Y %H:%M:%S')} ({a.astimezone(ZONE).tzname()})"
                                    f" - {b.astimezone(ZONE).strftime('%d/%m/%Y %H:%M:%S')} ({b.astimezone(ZONE).tzname()})")
        self.write_rows(rows)
        report=self.convert()
        self.assertEqual(report['normalized_hourly_records'],2)

    def test_labeled_fall_transition(self):
        first=dt.datetime(2025,10,26,0,tzinfo=UTC)
        rows=self.example_rows(first,12)
        for i,row in enumerate(rows):
            a=first+dt.timedelta(minutes=15*i);b=a+dt.timedelta(minutes=15)
            row['MTU (CET/CEST)']=(f"{a.astimezone(ZONE).strftime('%d/%m/%Y %H:%M:%S')} ({a.astimezone(ZONE).tzname()})"
                                    f" - {b.astimezone(ZONE).strftime('%d/%m/%Y %H:%M:%S')} ({b.astimezone(ZONE).tzname()})")
        self.write_rows(rows)
        report=self.convert()
        self.assertEqual(report['normalized_hourly_records'],3)

    def test_missing_value_rejected_by_default(self):
        rows=self.example_rows(dt.datetime(2025,1,1,0,tzinfo=UTC),4,[10,20,30,40])
        rows[2]['Generation (MW)']='N/A'
        self.write_rows(rows)
        with self.assertRaisesRegex(ValueError,'Missing selected generation'):
            self.convert()

    def test_missing_value_flagged_without_imputation(self):
        rows=self.example_rows(dt.datetime(2025,1,1,0,tzinfo=UTC),4,[10,20,30,40])
        rows[2]['Generation (MW)']='N/A'
        self.write_rows(rows)
        report=transform(self.infile,self.quarterfile,self.outfile,self.report,'BZN|DE-LU','Wind Onshore',2025,'flag')
        self.assertEqual(report['missing_15min_count'],1)
        with self.outfile.open(newline='') as f:result=list(csv.DictReader(f))
        self.assertEqual(result[0]['quality_flag'],'incomplete')
        self.assertEqual(result[0]['generation_mw'],'')

    def test_missing_value_interpolated_and_labelled(self):
        rows=self.example_rows(dt.datetime(2025,1,1,0,tzinfo=UTC),4,[10,20,30,40])
        rows[2]['Generation (MW)']='N/A'
        self.write_rows(rows)
        report=transform(self.infile,self.quarterfile,self.outfile,self.report,'BZN|DE-LU','Wind Onshore',2025,'interpolate')
        self.assertEqual(report['missing_15min_count'],1)
        with self.outfile.open(newline='') as f:result=list(csv.DictReader(f))
        self.assertEqual(result[0]['quality_flag'],'interpolated')
        self.assertEqual(result[0]['generation_mw'],'25.000000')

if __name__ == '__main__':unittest.main()
