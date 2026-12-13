"""E1 pilot evidence checks; NOT an independent EU RFNBO conformity assessment."""
from __future__ import annotations
import csv, tempfile, unittest
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import run_two_zone_pilot as pilot

class EmpiricalPilotEvidenceControls(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.out=Path(cls.temp.name)
        cls.original_hash=pilot.digest(ROOT/'data_demo'/'batches_v2.csv')
        pilot.run(ROOT,cls.out)
        def read(name):
            with (cls.out/name).open(newline='',encoding='utf-8') as f:
                return list(csv.DictReader(f))
        cls.hours=read('hourly_pilot_inputs.csv')
        cls.backing=read('pilot_backing_evidence_audit.csv')
        cls.engine=read('pilot_engine_results.csv')

    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

    def test_shifted_supply_timestamp_drives_wind_generation(self):
        h=next(r for r in self.hours if r['batch_id']=='RFNBO-H2-V2-0005')
        self.assertEqual(h['historical_reference_timestamp_utc'],'2025-04-01T12:00:00Z')
        self.assertEqual(h['plant_price_reference_timestamp_utc'],'2025-05-03T12:00:00Z')
        profiles,stats=pilot.read_hourly(ROOT/'data_empirical_input')
        b=next(r for r in pilot.eng.read_csv(ROOT/'data_demo'/'batches_v2.csv') if r['batch_id']==h['batch_id'])
        wind=profiles[b['energy_bidding_zone']][h['historical_reference_timestamp_utc']]
        expected=float(b['asset_capacity_mw'])*float(wind['generation_mw'])/stats[b['energy_bidding_zone']]['observed_peak_mw']
        self.assertAlmostEqual(float(h['renewable_generation_available_mwh']),expected,places=7)

    def test_low_price_exception_is_not_ppa_backing_proof(self):
        row=next(r for r in self.backing if r['batch_id']=='RFNBO-H2-V2-0017')
        verdict=next(r for r in self.engine if r['batch_id']==row['batch_id'])
        self.assertEqual(verdict['temporal_pass'],'True')
        self.assertEqual(row['pilot_window_backing_status'],'NOT_DEMONSTRATED_IN_PILOT_WINDOW')
        self.assertGreater(float(row['pilot_window_uncovered_claim_mwh']),12.0)
        self.assertEqual(row['full_ppa_backing_proven'],'False')

    def test_no_batch_claims_full_ppa_proof_from_pilot_alone(self):
        self.assertEqual(len(self.backing),10)
        self.assertTrue(all(row['full_ppa_backing_proven']=='False' for row in self.backing))
        self.assertEqual(len(self.hours),92)

    def test_allocations_do_not_exceed_empirical_supplying_hour(self):
        for row in self.hours:
            self.assertLessEqual(float(row['allocated_ppa_supply_mwh']),
                                 float(row['renewable_generation_available_mwh'])+1e-7)
            self.assertTrue(row['historical_reference_timestamp_utc'].startswith('2025-'))

    def test_original_synthetic_baseline_is_preserved(self):
        self.assertEqual(self.original_hash,pilot.digest(ROOT/'data_demo'/'batches_v2.csv'))

if __name__=='__main__': unittest.main()
