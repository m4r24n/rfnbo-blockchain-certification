"""Targeted controls for incomplete PPA evidence and batch allocation collisions."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from audit_renewable_backing import audit_batch, audit_shared_allocations


class RenewableBackingAuditTest(unittest.TestCase):
    def setUp(self):
        self.batch={'batch_id':'B01','renewable_installation_id':'ASSET1',
            'energy_input_mwh':'18','contracted_ppa_mwh':'20',
            'ppa_signed':'True','renewable_electricity_claimed':'True'}
        self.hours=[{'timestamp_utc':'2029-01-01T00:00:00Z',
            'renewable_supply_timestamp_utc':'2029-01-01T00:00:00Z',
            'electrolyser_load_mwh':'18','allocated_ppa_supply_mwh':'5.79',
            'renewable_generation_available_mwh':'5.79'}]

    def test_0017_window_shortfall_is_not_proof_of_full_month_failure(self):
        a=audit_batch(self.batch,self.hours)
        self.assertEqual(a['status'],'NOT_DEMONSTRATED_IN_AVAILABLE_EVIDENCE')
        self.assertAlmostEqual(a['selected_window_uncovered_mwh'],12.21)
        self.assertFalse(a['certification_evidence_gate_pass'])

    def test_temporal_price_exception_does_not_set_backing_evidence_flags(self):
        a=audit_batch(self.batch,self.hours)
        self.assertIn('FULL_PPA_EVIDENCE_NOT_VERIFIED',a['issue_codes'])

    def test_more_allocation_than_generation_is_inconsistent(self):
        self.hours[0]['allocated_ppa_supply_mwh']='19'
        self.assertEqual(audit_batch(self.batch,self.hours)['status'],'INCONSISTENT_INPUTS')

    def test_missing_ppa_fails_basic_condition(self):
        self.batch['ppa_signed']='False'
        self.assertEqual(audit_batch(self.batch,self.hours)['status'],'BASIC_BACKING_CONDITION_FAILED')

    def test_contract_amount_below_claim_fails(self):
        self.batch['contracted_ppa_mwh']='10'
        self.assertEqual(audit_batch(self.batch,self.hours)['status'],'BASIC_BACKING_CONDITION_FAILED')

    def test_an_incomplete_evidence_manifest_cannot_pass(self):
        self.hours[0]['allocated_ppa_supply_mwh']='18'
        self.hours[0]['renewable_generation_available_mwh']='20'
        a=audit_batch(self.batch,self.hours,plant_meter_verified=True)
        self.assertFalse(a['certification_evidence_gate_pass'])

    def test_evidence_complete_in_unit_test_can_pass_accounting(self):
        self.hours[0]['allocated_ppa_supply_mwh']='18'
        self.hours[0]['renewable_generation_available_mwh']='20'
        a=audit_batch(self.batch,self.hours,plant_meter_verified=True,
            all_ppa_periods_complete=True,ppa_contract_verified=True,allocation_ledger_complete=True)
        self.assertEqual(a['status'],'EVIDENCE_ACCOUNTING_CHECK_PASSED')

    def test_overallocation_across_batches_is_detected(self):
        twin=dict(self.batch,batch_id='B02')
        problems=audit_shared_allocations([self.batch,twin],{'B01':self.hours,'B02':self.hours})
        self.assertIn('CROSS_BATCH_DOUBLE_ALLOCATION',problems['B01'])
        self.assertIn('CROSS_BATCH_DOUBLE_ALLOCATION',problems['B02'])

    def test_nonoverlapping_assets_do_not_conflict(self):
        twin=dict(self.batch,batch_id='B02',renewable_installation_id='ASSET2')
        problems=audit_shared_allocations([self.batch,twin],{'B01':self.hours,'B02':self.hours})
        self.assertEqual(dict(problems),{})

    def test_invalid_numeric_measurements_rejected(self):
        self.hours[0]['allocated_ppa_supply_mwh']='nan'
        with self.assertRaises(ValueError):audit_batch(self.batch,self.hours)

    def test_duplicate_asset_hour_within_batch_rejected(self):
        # Sum load must also reconcile to ensure test targets duplicates.
        h1=dict(self.hours[0],electrolyser_load_mwh='9',allocated_ppa_supply_mwh='3')
        h2=dict(h1)
        self.assertEqual(audit_batch(self.batch,[h1,h2])['status'],'INCONSISTENT_INPUTS')


if __name__=='__main__':unittest.main()
