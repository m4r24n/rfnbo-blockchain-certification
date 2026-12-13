from pathlib import Path
import pandas as pd, numpy as np, matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
P=Path(__file__).resolve().parent
R=P/'raw'
tx=pd.read_csv(R/'e2_transactions.csv'); rd=pd.read_csv(R/'e2_reads.csv'); http=pd.read_csv(R/'e2_missing_api_ipfs.csv'); local=pd.read_csv(R/'e2_local_stage_timings.csv'); integ=pd.read_csv(R/'e2_integrated_api_timings.csv'); fee=pd.read_csv(R/'e2_transaction_fee_details.csv')
good=tx[tx.receipt_status==1]; rng=np.random.default_rng(42); rows=[]; primary=[]
def stats(cat,op,metric,x,main=False,ci=True):
 x=np.asarray(x.dropna(),float); n=len(x)
 if not n:return
 b=np.percentile(np.median(rng.choice(x,(10000,n)),axis=1),[2.5,97.5]) if ci else [np.nan,np.nan]
 rows.append([cat,op,metric,n,x.mean(),x.std(ddof=1) if n>1 else np.nan,np.median(x),np.percentile(x,95),x.min(),x.max(),*b])
 if main:primary.append((op,x))
for op,g in good.groupby('operation'):
 for m in ['send_to_receipt_ms','build_sign_ms','submission_ms','receipt_wait_ms','total_ms']:stats('direct_write',op,m,g[m],m=='send_to_receipt_ms')
for op,g in rd[~rd.operation.str.endswith('_error')].groupby('operation'):stats('direct_rpc',op,'elapsed_ms',g.elapsed_ms,True)
for cat,d in [('http',http),('local_component',local)]:
 for op,g in d[d.success==1].groupby('operation'):stats(cat,op,'elapsed_ms',g.elapsed_ms,cat=='http')
for op,g in integ[integ.success==1].groupby('operation'):
 for m in ['api_total_ms','handler_total_ms','validation_ms','ipfs_handler_ms','build_sign_ms','submission_ms','receipt_wait_ms','send_to_receipt_ms','sqlite_ms','workflow_total_ms']:stats('supplementary',op,m,g[m],ci=False)
s=pd.DataFrame(rows,columns=['category','operation','metric','n','mean_ms','sd_ms','median_ms','p95_ms','min_ms','max_ms','median_ci95_lower_ms','median_ci95_upper_ms']); s.to_csv(P/'latency_statistics.csv',index=False,float_format='%.6f')
# Match receipt audit independently within uploaded data.
joined=tx.merge(fee,on='tx_hash',suffixes=('_raw','_audit'),validate='one_to_one'); assert len(joined)==len(tx)==len(fee)==61
for k in ['gas_used','receipt_status','block_number','effective_gas_price_wei','operation','certificate_id','day']:assert (joined[k+'_raw']==joined[k+'_audit']).all(),k
assert (fee.base_fee_wei+fee.effective_priority_fee_wei==fee.effective_gas_price_wei).all()
assert (fee.gas_used*fee.effective_gas_price_wei==fee.transaction_fee_wei).all()
assert fee.target_contract.str.lower().eq('0x90d2f55ce7090211bf589403cfdad66cc2735f36').all()
assert good.groupby(['day','operation']).size().eq(10).all()
assert good.groupby('operation').certificate_id.nunique().eq(30).all()
assert http[http.success==1].groupby('operation').size().eq(30).all()
assert local[local.success==1].groupby('operation').size().eq(30).all()
assert integ.groupby('operation').size().eq(3).all()
fee[fee.receipt_status==1].groupby('operation')[['gas_used','base_fee_wei','effective_priority_fee_wei','effective_gas_price_wei','transaction_fee_wei']].agg(['count','min','median','max']).to_csv(P/'fee_summary.csv')
fail=pd.concat([tx[tx.receipt_status!=1].assign(category='direct_write'),rd[rd.operation.str.endswith('_error')].assign(category='direct_rpc'),http[http.success!=1].assign(category='http')],ignore_index=True);fail.to_csv(P/'failed_observations.csv',index=False)
plt.rcParams.update({'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'svg.fonttype':'none'})
labels=['Issuance','Revocation','Retrieval','Verification','API retrieval','IPFS upload','API verification','Rule rejection']
fig,axs=plt.subplots(1,2,figsize=(10,4.6),gridspec_kw={'width_ratios':[1,1.9]})
for ax,items,labs,unit,scale in [(axs[0],primary[:2],labels[:2],'s',1000),(axs[1],primary[2:],labels[2:],'ms',1)]:
 ax.boxplot([x/scale for _,x in items],tick_labels=labs,vert=False,showmeans=True);ax.invert_yaxis();ax.set_xlabel('Latency ('+unit+')');ax.grid(axis='x',alpha=.2)
axs[0].set_title('A  Confirmed writes');axs[1].set_title('B  RPC and HTTP paths');fig.tight_layout()
for ext in ['svg','png']:fig.savefig(P/f'figure_latency_boxplots.{ext}',dpi=300,bbox_inches='tight')
plt.close(fig)
# Per-trial, contemporaneous, nonoverlapping handler stages; residual captures other handler work.
records=[]
for _,r in integ[integ.operation.isin(['issuance','revocation'])].iterrows():
 stages={k:float(r[k]) if pd.notna(r[k]) else 0 for k in ['validation_ms','build_sign_ms','submission_ms','receipt_wait_ms','sqlite_ms']}; residual=r.handler_total_ms-sum(stages.values());assert residual>=-0.01
 records.append(dict(trial=r.trial,operation=r.operation,**stages,other_handler_ms=max(0,residual),http_overhead_ms=r.api_total_ms-r.handler_total_ms))
st=pd.DataFrame(records);st.to_csv(P/'integrated_stage_breakdown.csv',index=False)
fig,ax=plt.subplots(figsize=(9,4.8)); left=np.zeros(len(st));
for k in st.columns[2:]:
 vals=st[k].to_numpy()/1000;ax.barh(range(len(st)),vals,left=left,label=k.replace('_ms','').replace('_',' ').capitalize());left+=vals
ax.set_yticks(range(len(st)),[f'{o.capitalize()} {i}' for o,i in zip(st.operation,st.trial)]);ax.invert_yaxis();ax.set_xlabel('Time (s)');ax.legend(ncol=3,loc='upper center',bbox_to_anchor=(.5,-.17),frameon=False);ax.grid(axis='x',alpha=.2);fig.tight_layout()
for ext in ['svg','png']:fig.savefig(P/f'figure_stage_breakdown.{ext}',dpi=300,bbox_inches='tight')
plt.close(fig)
print(s[(s.category.isin(['http','local_component']))|((s.category=='supplementary')&s.metric.isin(['api_total_ms','workflow_total_ms']))].round(3).to_string(index=False));print(st.to_string(index=False)); print('primary order', [a for a,b in primary]);print('PASS')
