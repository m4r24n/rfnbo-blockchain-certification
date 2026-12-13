#!/usr/bin/env python3
"""E1: compare candidate model to an independently implemented reference oracle.

This verifies controlled software agreement, NOT empirical regulatory accuracy.
"""
import argparse, copy, csv, json, sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import generate_dataset_v2 as g
import e1_final_engine as engine
import e1_reference_oracle as reference

def scores(tp,tn,fp,fn):
    prec=tp/(tp+fp) if tp+fp else None
    rec=tp/(tp+fn) if tp+fn else None
    f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else None
    return {'tp':tp,'tn':tn,'fp':fp,'fn':fn,'precision':round(prec,6) if prec is not None else None,
        'recall':round(rec,6) if rec is not None else None,'f1':round(f1,6) if f1 is not None else None}

def execute(root):
    root=Path(root)
    batches=g.read_csv(root/'batches_e1.csv');rows=g.read_csv(root/'hourly_operations_e1.csv')
    input_series=defaultdict(list)
    for r in rows:input_series[r['batch_id']].append(r)
    confusion={k:[0,0,0,0] for k in ('eligible',)+engine.RULES}
    refrows=[]; differences=[]
    eligible=[]
    for b in batches:
        bid=b['batch_id'];cand=engine.assess(b,input_series[bid]);truth=reference.oracle(b,input_series[bid]);refrows.append(truth)
        if cand['eligible']:eligible.append(bid)
        for name in confusion:
            want=truth['eligible'] if name=='eligible' else not truth[f'{name}_pass']
            got=cand['eligible'] if name=='eligible' else not cand[f'{name}_pass']
            bucket=0 if want and got else 3 if want else 2 if got else 1
            confusion[name][bucket]+=1
            if want!=got:differences.append({'batch_id':bid,'dimension':name,'reference':want,'candidate':got})
    summary=[{'dimension':k,**scores(*v)} for k,v in confusion.items()]
    g.write_csv(root/'reference_oracle_results.csv',refrows)
    g.write_csv(root/'candidate_vs_reference.csv',summary)
    g.write_csv(root/'candidate_reference_disagreements.csv',differences,
       ['batch_id','dimension','reference','candidate'])
    # Each eligible batch: meaningful one-field changes. For existing temporal exceptions,
    # timestamp mutation is expected NOT to flip if that hour is price-exempt.
    mutations=[]
    bybatch={b['batch_id']:b for b in batches}
    for bid in eligible:
        b=bybatch[bid];hrs=input_series[bid]
        for dimension in ('additionality','temporal','geographic','ghg','signature','audit','yield'):
            candidate=copy.deepcopy(b);modified=copy.deepcopy(hrs)
            applicable=True
            if dimension=='additionality':candidate['ppa_signed']='False'
            elif dimension=='temporal':
                selected=next((r for r in modified if not engine.market_hour_exception(r)),None)
                if selected is None:applicable=False
                else:
                    stamp=g.utc(selected['renewable_supply_timestamp_utc'])
                    import datetime as dt
                    interval=dt.timedelta(hours=1 if candidate['production_start_utc'][:4]>='2030' else 35*24)
                    selected['renewable_supply_timestamp_utc']=g.iso(stamp+interval)
            elif dimension=='geographic':
                if candidate['producer_bidding_zone']==candidate['energy_bidding_zone']:
                    # Changing only zone without changing price evidence does not establish
                    # a meaningful geographically valid comparator; skip instead of cheating.
                    applicable=False
                else:
                    modified[0]['renewable_day_ahead_price_eur_mwh']=str(float(modified[0]['plant_day_ahead_price_eur_mwh'])-1)
            elif dimension=='ghg':candidate['ep_gco2eq_mj']='40'
            elif dimension=='signature':candidate['signature_hex']=''
            elif dimension=='audit':candidate['audit_completed_at_utc']=''
            elif dimension=='yield':candidate['hydrogen_output_kg']=str(float(candidate['energy_input_mwh'])*22.01)
            if applicable:
                observed=engine.assess(candidate,modified)
                checked=reference.oracle(candidate,modified)
                detected=not observed[f'{dimension}_pass']
                # If a single timestamp shift does not cause a shortfall, it must not be
                # represented as a failed mutation. Record actual reference expectation.
                expected=not checked[f'{dimension}_pass']
            else:
                detected=expected=None
            mutations.append({'batch_id':bid,'mutated_rule':dimension,'applicable':applicable,
                              'reference_detected':expected,'candidate_detected':detected,
                              'candidate_matches_reference':(detected==expected if applicable else None)})
    g.write_csv(root/'mutation_tests.csv',mutations)
    tested=[r for r in mutations if r['applicable']]
    agreement=sum(r['candidate_matches_reference'] for r in tested)
    report={'n':len(batches),'candidate_reference_disagreements':len(differences),
        'eligible_batches_mutated':len(eligible),'mutation_attempts':len(mutations),
        'mutation_applicable':len(tested),'mutation_reference_agreement':agreement,
        'reference_oracle_not_accredited':'Independent second software evaluator on controlled synthetic scenarios; no real PPA or regulator labels.'}
    (root/'e1_crosscheck_summary.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--data',default='data_e1_final');args=p.parse_args()
    print(json.dumps(execute(args.data),indent=2))
