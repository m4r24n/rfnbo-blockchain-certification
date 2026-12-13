"""Additional smoke tests; these do not establish EU RFNBO legal conformity."""
import sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import run_two_zone_pilot as p

class TwoZonePilotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.zone,cls.stats=p.read_hourly(ROOT/'data_empirical_input')

    def test_both_zones_have_8760_hours(self):
        self.assertEqual(set(self.zone),{'DE_LU','FR'})
        for z in self.zone:self.assertEqual(len(self.zone[z]),8760)

    def test_missing_hours_remain_unfilled(self):
        self.assertEqual(len(self.stats['DE_LU']['missing_generation_hours']),1)
        self.assertEqual(len(self.stats['FR']['missing_generation_hours']),10)

    def test_strict_2025_alignment(self):
        self.assertEqual(set(self.zone['DE_LU']),set(self.zone['FR']))

    def test_refuses_to_invent_missing_value(self):
        for z in self.zone:
            missing=self.stats[z]['missing_generation_hours'][0]
            from datetime import datetime
            simulated=datetime.fromisoformat(missing.replace('Z','+00:00')).replace(year=2029)
            with self.assertRaisesRegex(ValueError,'Historical generation missing'):
                p.lookup_history(self.zone,z,simulated.strftime('%Y-%m-%dT%H:%M:%SZ'))

    def test_low_wind_retained(self):
        self.assertGreater(self.stats['DE_LU']['observed_low_wind_hours_below_10pct_of_peak'],0)
        self.assertGreater(self.stats['FR']['observed_low_wind_hours_below_10pct_of_peak'],0)

    def test_pilot_output_and_no_silent_scenario_forcing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as temp:
            report=p.run(ROOT,Path(temp))
            self.assertEqual(report['number_pilot_batches'],10)
            self.assertEqual(report['number_hourly_operation_rows'],92)
            result=p.eng.read_csv(Path(temp)/'old_scenarios_vs_empirical_results_NOT_ACCURACY.csv')
            self.assertEqual(len(result),10)
            cross=next(x for x in result if x['batch_id']=='RFNBO-H2-V2-0024')
            self.assertEqual(cross['empirical_replay_eligible'],'False')
            self.assertEqual(cross['matches_old_scenario_label'],'False')
            for hour in p.eng.read_csv(Path(temp)/'hourly_pilot_inputs.csv'):
                self.assertLessEqual(float(hour['allocated_ppa_supply_mwh']),
                                     float(hour['renewable_generation_available_mwh'])+1e-7)
                self.assertEqual(hour['price_data_origin'],'ENTSOE_2025_HOURLY_MEAN_REPLAY')

    def test_no_data_demo_overwrite(self):
        # This tool is deliberately output-only; the inputs must remain unchanged.
        import tempfile
        source=ROOT/'data_demo'/'batches_v2.csv'
        before=p.digest(source)
        with tempfile.TemporaryDirectory() as temp:
            p.run(ROOT,Path(temp))
        self.assertEqual(p.digest(source),before)

    def test_only_observed_prices_and_wind_in_pilot(self):
        for z in self.zone:
            row=self.zone[z]['2025-01-01T00:00:00Z']
            self.assertEqual(row['generation_data_quality'],'observed')
            self.assertTrue(row['day_ahead_price_eur_mwh'])

if __name__=='__main__':unittest.main()
