"""Run from project root: python -m unittest discover -s tests -v"""
import copy, csv, datetime as dt, hashlib, json, sys, unittest
from pathlib import Path
from collections import defaultdict
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import generate_dataset_v2 as eng

class EvaluationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder=ROOT/'data_demo'
        cls.batches=eng.read_csv(folder/'batches_v2.csv')
        cls.hours=defaultdict(list)
        for r in eng.read_csv(folder/'hourly_operations_v2.csv'):
            cls.hours[r['batch_id']].append(r)
        cls.oracle=eng.read_csv(folder/'evaluation_only'/'injection_log_ground_truth.csv')
        cls.computed=eng.read_csv(folder/'evaluation_results_v2.csv')

    def case(self,scenario):
        for b,o in zip(self.batches,self.oracle):
            if o['injected_scenario']==scenario:return copy.deepcopy(b),copy.deepcopy(self.hours[b['batch_id']])
        raise AssertionError(f'No {scenario}')

    def test_all_350_against_predefined_ground_truth(self):
        self.assertEqual(len(self.batches),350)
        self.assertEqual(set(b['batch_id'] for b in self.batches),set(o['batch_id'] for o in self.oracle))
        self.assertEqual(len(self.computed),350)
        for b,o in zip(self.batches,self.oracle):
            res=eng.evaluate(b,self.hours[b['batch_id']])
            self.assertEqual(res['eligible'],eng.bol(o['expected_eligible']),b['batch_id'])
            self.assertEqual(set(filter(None,res['failures'].split(';'))),
                             set(filter(None,o['expected_failures'].split(';'))),b['batch_id'])

    def test_signature_verified_cryptographically(self):
        b,h=self.case('valid')
        self.assertTrue(eng.verify_signature(b))
        b['evidence_sha256']='f'*64
        self.assertFalse(eng.verify_signature(b))

    def test_ghg_exact_thresholds(self):
        b,h=self.case('valid')
        # directly set Annex E expression to 28.2 => 70.00% ; 28.2094 => 69.99%
        for intensity,expected in [(28.2,True),(28.2094,False)]:
            b['ei_elastic_gco2eq_mj']=str(intensity)
            for key in ('ei_rigid_gco2eq_mj','ep_gco2eq_mj','etd_gco2eq_mj'):
                b[key]='0'
            self.assertEqual(eng.evaluate(b,h)['ghg_pass'],expected)

    def test_yield_thresholds(self):
        b,h=self.case('valid')
        for v,expected in [(22.0,True),(22.01,False)]:
            b['hydrogen_output_kg']=str(float(b['energy_input_mwh'])*v)
            self.assertEqual(eng.evaluate(b,h)['yield_pass'],expected)

    def test_commissioning_exact_36_months(self):
        b,h=self.case('boundary_age_pass')
        self.assertTrue(eng.evaluate(b,h)['additionality_pass'])
        b['renewable_commissioning_date']=eng.month_minus(dt.date.fromisoformat(b['electrolyser_commissioning_date']),37).isoformat()
        self.assertFalse(eng.evaluate(b,h)['additionality_pass'])

    def test_2038_end_of_transition(self):
        b,h=self.case('transitional_exemption')
        self.assertTrue(eng.evaluate(b,h)['additionality_pass'])
        b['production_start_utc']='2038-01-01T10:00:00Z'
        self.assertFalse(eng.evaluate(b,h)['additionality_pass'])

    def test_monthly_hourly_regimes(self):
        for scenario,expected in [('temporal_monthly',False),('temporal_hourly',False),('low_price_exception',True),
            ('hour_edge_fail',False),('month_edge_pass',True)]:
            b,h=self.case(scenario)
            self.assertEqual(eng.evaluate(b,h)['temporal_pass'],expected,scenario)

    def test_geographic_zone_and_price(self):
        for scenario,expected in [('geographic_unconnected',False),('geographic_price',False),('geographic_cross_zone_pass',True)]:
            b,h=self.case(scenario)
            self.assertEqual(eng.evaluate(b,h)['geographic_pass'],expected,scenario)

    def test_dst_unambiguous_utc(self):
        from zoneinfo import ZoneInfo
        b,h=self.case('dst_utc_boundary')
        utc_hours=[eng.utc(v['timestamp_utc']) for v in h]
        self.assertEqual(len(utc_hours),len(set(utc_hours)))
        self.assertEqual(len(h),int((eng.utc(b['production_end_utc'])-eng.utc(b['production_start_utc'])).total_seconds()/3600))
        # Selected timestamps must cover autumn UTC offset transition in Europe/Berlin
        offsets={v.astimezone(ZoneInfo('Europe/Berlin')).utcoffset() for v in utc_hours}
        self.assertEqual(len(offsets),2)

    def test_no_future_commissioning_and_supply_capacity(self):
        for b in self.batches:
            prod=eng.utc(b['production_start_utc']).date()
            self.assertLessEqual(dt.date.fromisoformat(b['electrolyser_commissioning_date']),prod)
            self.assertLessEqual(dt.date.fromisoformat(b['renewable_commissioning_date']),prod)
            span=(eng.utc(b['production_end_utc'])-eng.utc(b['production_start_utc'])).total_seconds()/3600
            self.assertEqual(len(self.hours[b['batch_id']]),span)
            for h in self.hours[b['batch_id']]:
                self.assertLessEqual(float(h['allocated_ppa_supply_mwh']),float(h['renewable_generation_available_mwh'])+1e-6)

    def test_provenance_and_evidence_hashes(self):
        for b in self.batches:
            f=ROOT/'data_demo'/'evidence_sample'/(b['batch_id']+'.json')
            self.assertEqual(eng.sha(f.read_bytes()),b['evidence_sha256'])
            self.assertEqual(b['data_profile_mode'],'FULLY_SYNTHETIC_DEMO')

    def test_every_valid_batch_mutation_flip(self):
        for b in self.batches:
            hs=self.hours[b['batch_id']]
            if not eng.evaluate(b,hs)['eligible']:continue
            for rule in ('additionality','temporal','geographic','ghg','signature','audit','yield'):
                altered=copy.deepcopy(b); changed=copy.deepcopy(hs)
                if rule=='additionality':altered['ppa_signed']='False'
                if rule=='temporal':
                    for h in changed:
                        h['allocated_ppa_supply_mwh']='0'
                        h['plant_day_ahead_price_eur_mwh']='65'
                if rule=='geographic':altered['producer_bidding_zone']='FR';altered['energy_bidding_zone']='NL'
                if rule=='ghg':altered['ei_elastic_gco2eq_mj']='50'
                if rule=='signature':altered['signature_hex']=''
                if rule=='audit':altered['audit_completed_at_utc']=''
                if rule=='yield':altered['hydrogen_output_kg']=str(float(b['energy_input_mwh'])*22.01)
                result=eng.evaluate(altered,changed)
                self.assertFalse(result['eligible'],f'{b["batch_id"]} {rule}')
                self.assertFalse(result[f'{rule}_pass'],f'{b["batch_id"]} {rule}')

if __name__=='__main__':unittest.main()
