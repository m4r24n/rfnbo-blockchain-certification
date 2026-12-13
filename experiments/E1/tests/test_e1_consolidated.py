"""Publication-oriented E1 cross-checks for the two-zone counterfactual design."""
import copy,csv,hashlib,json,math,sys,tempfile,unittest
from collections import defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
import generate_dataset_v2 as g
import e1_final_engine as engine
import e1_reference_oracle as oracle
import run_e1_final_experiment as run

class FinalE1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        d=ROOT/'data_e1_final'
        cls.batches=g.read_csv(d/'batches_e1.csv')
        cls.hours=g.read_csv(d/'hourly_operations_e1.csv')
        cls.results=g.read_csv(d/'evaluation_results_e1.csv')
        cls.injection=g.read_csv(d/'scenario_injection_log.csv')
        cls.by=defaultdict(list)
        for h in cls.hours:cls.by[h['batch_id']].append(h)
        cls.bytype={}
        for b,o in zip(cls.batches,cls.injection):cls.bytype.setdefault(o['scenario'],b)
    def check(self,scenario):
        b=self.bytype[scenario]
        return engine.assess(b,self.by[b['batch_id']])
    def test_350_reloaded_signature_and_decisions(self):
        self.assertEqual(len(self.batches),350)
        self.assertEqual(sum(engine.assess(b,self.by[b['batch_id']])['eligible'] for b in self.batches),105)
    def test_actual_reference_is_separate_from_labels(self):
        self.assertNotIn('scenario',self.batches[0]);self.assertNotIn('eligible',self.batches[0]);self.assertNotIn('decision',self.batches[0])
        self.assertEqual(len(set(x['batch_id'] for x in self.batches)),350)
    def test_source_timestamp_and_quarter_evidence(self):
        for h in self.hours:
            self.assertEqual(h['source_year'],'2025')
            self.assertEqual(h['data_quality'],'observed')
            self.assertEqual(len(json.loads(h['plant_price_quarters_json'])),4)
            self.assertTrue(math.isfinite(float(h['plant_day_ahead_price_eur_mwh'])))
    def test_all_realized_allocations_meet_asset_limit(self):
        for h in self.hours:self.assertLessEqual(float(h['allocated_ppa_supply_mwh']),float(h['renewable_generation_available_mwh'])+1e-6)
    def test_no_duplicate_asset_hour(self):
        seen=set()
        for b in self.batches:
            for h in self.by[b['batch_id']]:
                key=(b['renewable_installation_id'],h['renewable_supply_timestamp_utc'])
                self.assertNotIn(key,seen);seen.add(key)
    def test_low_wind_retained_as_negative_scenario(self):
        b=self.bytype['low_wind_shortfall']
        self.assertFalse(self.check('low_wind_shortfall')['eligible'])
        self.assertIn('additionality',self.check('low_wind_shortfall')['failures'].split(';'))
    def test_temporal_month_and_hour_fail(self):
        self.assertFalse(self.check('temporal_month_shift')['temporal_pass'])
        self.assertFalse(self.check('temporal_hour_shift')['temporal_pass'])
    def test_low_price_does_not_excuse_physical_backing(self):
        b=self.bytype['low_price_hour_exception'];h=copy.deepcopy(self.by[b['batch_id']])
        self.assertTrue(self.check('low_price_hour_exception')['temporal_pass'])
        for row in h:row['allocated_ppa_supply_mwh']='0'
        result=engine.assess(b,h)
        self.assertTrue(result['temporal_pass']);self.assertFalse(result['additionality_pass'])
        self.assertFalse(result['eligible'])
    def test_geographic_price_uses_observed_negative_prices(self):
        self.assertTrue(self.check('cross_zone_pass')['geographic_pass'])
        self.assertFalse(self.check('cross_zone_fail')['geographic_pass'])
        b=copy.deepcopy(self.bytype['cross_zone_pass']);r=copy.deepcopy(self.by[b['batch_id']])
        r[0]['renewable_day_ahead_price_eur_mwh']='-999'
        self.assertFalse(engine.assess(b,r)['geographic_pass'])
    def test_ghg_70_percent_boundary(self):
        p=self.check('ghg_70_boundary_pass');f=self.check('ghg_70_boundary_fail')
        self.assertTrue(p['ghg_pass']);self.assertFalse(f['ghg_pass'])
        self.assertAlmostEqual(p['ghg_intensity_gco2eq_mj'],28.2,places=4)
    def test_36_month_and_2038_transition(self):
        self.assertTrue(self.check('age_36_boundary_pass')['additionality_pass'])
        self.assertTrue(self.check('transition_2029_exempt')['additionality_pass'])
        self.assertFalse(self.check('transition_2038_failure')['additionality_pass'])
    def test_independent_reference_agreement(self):
        for b in self.batches:
            x=engine.assess(b,self.by[b['batch_id']]);y=oracle.oracle(b,self.by[b['batch_id']])
            self.assertEqual(x['eligible'],y['eligible'],b['batch_id'])
            for k in engine.RULES:self.assertEqual(x[f'{k}_pass'],y[f'{k}_pass'],(b['batch_id'],k))
    def test_scenario_expectations_are_not_engine_labels(self):
        truth={r['batch_id']:r for r in self.injection}
        for b in self.batches:
            pred=engine.assess(b,self.by[b['batch_id']]);scenario=truth[b['batch_id']]
            self.assertEqual(pred['eligible'],g.bol(scenario['intended_eligible']))
    def test_seed_repeatability(self):
        with tempfile.TemporaryDirectory() as f:
            a=Path(f)/'a';z=Path(f)/'z'
            run.emit(a,ROOT/'data_empirical_input',count=20,seed=20261014)
            run.emit(z,ROOT/'data_empirical_input',count=20,seed=20261014)
            for fn in ('batches_e1.csv','hourly_operations_e1.csv','evaluation_results_e1.csv','scenario_injection_log.csv'):
                self.assertEqual(hashlib.sha256((a/fn).read_bytes()).digest(),hashlib.sha256((z/fn).read_bytes()).digest())

if __name__=='__main__':unittest.main()
