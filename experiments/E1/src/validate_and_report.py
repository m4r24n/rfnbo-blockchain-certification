#!/usr/bin/env python3
"""E1 reproducibility metrics: scenario-oracle confusion and mutational sensitivity.
Not independent industrial ground truth; truth is controlled experimental injection log.
"""
import argparse, copy, csv, json, sys
from collections import Counter,defaultdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import generate_dataset_v2 as g

REASONS=('additionality','temporal','geographic','ghg','signature','audit','yield')

def scores(tp,tn,fp,fn):
    return {'tp':tp,'tn':tn,'fp':fp,'fn':fn,
        'precision':round(tp/(tp+fp),6) if tp+fp else None,
        'recall':round(tp/(tp+fn),6) if tp+fn else None,
        'f1':round(2*tp/(2*tp+fp+fn),6) if 2*tp+fp+fn else None,
        'accuracy':round((tp+tn)/(tp+tn+fp+fn),6) if tp+tn+fp+fn else None}

def report(root):
    root=Path(root)
    inputs=g.read_csv(root/'batches_v2.csv');hourrows=g.read_csv(root/'hourly_operations_v2.csv')
    oracle=g.read_csv(root/'evaluation_only'/'injection_log_ground_truth.csv')
    recorded=g.read_csv(root/'evaluation_results_v2.csv')
    hours=defaultdict(list)
    for h in hourrows:hours[h['batch_id']].append(h)
    by_expected={r['batch_id']:r for r in oracle}
    confusion=[]
    for key in ('eligible',)+REASONS:
        tp=tn=fp=fn=0
        for b in inputs:
            exp=by_expected[b['batch_id']]
            fresh=g.evaluate(b,hours[b['batch_id']])
            expected=(g.bol(exp['expected_eligible']) if key=='eligible' else key in exp['expected_failures'].split(';'))
            got=(fresh['eligible'] if key=='eligible' else not fresh[f'{key}_pass'])
            if expected and got:tp+=1
            elif expected and not got:fn+=1
            elif not expected and got:fp+=1
            else:tn+=1
        confusion.append({'dimension':key,**scores(tp,tn,fp,fn)})
    g.write_csv(root/'evaluation_only'/'confusion_matrix_per_rule.csv',confusion)
    mutations=[]
    eligible_ids=[]
    for b in inputs:
        current=g.evaluate(b,hours[b['batch_id']])
        if not current['eligible']:continue
        eligible_ids.append(b['batch_id'])
        for rule in REASONS:
            changed=copy.deepcopy(b);changed_hours=copy.deepcopy(hours[b['batch_id']])
            if rule=='additionality':changed['ppa_signed']='False'
            if rule=='temporal':
                for h in changed_hours:h['allocated_ppa_supply_mwh']='0';h['plant_day_ahead_price_eur_mwh']='60'
            if rule=='geographic':changed['producer_bidding_zone']='FR';changed['energy_bidding_zone']='NL'
            if rule=='ghg':changed['ei_elastic_gco2eq_mj']='50'
            if rule=='signature':changed['signature_hex']=''
            if rule=='audit':changed['audit_completed_at_utc']=''
            if rule=='yield':changed['hydrogen_output_kg']=str(float(b['energy_input_mwh'])*22.01)
            result=g.evaluate(changed,changed_hours)
            mutations.append({'batch_id':b['batch_id'],'mutated_dimension':rule,
              'original_eligible':True,'mutated_eligible':result['eligible'],
              'targeted_rule_detected':not result[f'{rule}_pass'],
              'detected_failure_set':result['failures']})
    g.write_csv(root/'evaluation_only'/'mutation_test_results.csv',mutations)
    failed=[r for r in mutations if g.bol(r['mutated_eligible']) or not g.bol(r['targeted_rule_detected'])]
    stats={'batches':len(inputs),'hourly_rows':len(hourrows),'scenario_types':len(set(o['injected_scenario'] for o in oracle)),
       'eligible':len(eligible_ids),'rejected':len(inputs)-len(eligible_ids),'scenarios_agree':all(r['fp']==0 and r['fn']==0 for r in confusion),
       'mutation_attempts':len(mutations),'mutation_detected':len(mutations)-len(failed),
       'mutation_score':round(1-len(failed)/len(mutations),6) if mutations else None,
       'independence_caveat':'Expected outcomes are injected experimental design labels, not empirical regulatory ground truth.',
       'empirical_profile_used':any(r['data_profile_mode']!='FULLY_SYNTHETIC_DEMO' for r in inputs)}
    (root/'evaluation_only'/'e1_validation_summary.json').write_text(json.dumps(stats,indent=2),encoding='utf-8')
    print(json.dumps(stats,indent=2))
    if not stats['scenarios_agree'] or failed:raise SystemExit('Validation did not pass')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--data',default='data_demo');args=p.parse_args()
    report(args.data)
