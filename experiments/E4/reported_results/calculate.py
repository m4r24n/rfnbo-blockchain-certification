import csv, statistics, datetime, pathlib
import matplotlib.pyplot as plt
p=pathlib.Path(__file__).parent
v=[.8527,.6235,.6523,.7395,.7695,.6261,.7823,.9007,1.602,1.409,1.139,1.020,.795,.8635,1.986,.8105,.5427,2.169,.758,.7026,.5453,.8054,.8392,1.440,1.445,1.222,1.080,4.755,8.321,7.063]
def write(name,header,rows):
 with (p/name).open('w',newline='') as f:
  w=csv.writer(f);w.writerow(header);w.writerows(rows)
write('mainnet_daily_gas.csv',['date','daily_average_gwei'],[(datetime.date(2026,11,6)+datetime.timedelta(days=i),x) for i,x in enumerate(v)])
fx=1323.92
sc={'low':min(v),'median':statistics.median(v),'high':max(v)}
rows=[]
for env,gs,prices in [('Ethereum mainnet local gas proxy',[239302,81781],sc),('Higher gas sensitivity (Sepolia gas units only)',[1025094,467961],sc),('Base mainnet execution only',[239134,77291],{'snapshot':.01})]:
 for op,g in zip(['issuance','revocation'],gs):
  for s,x in prices.items(): rows.append([env,op,s,g,x,fx,g*x*1e-9*fx])
write('cost_per_operation.csv',['environment','operation','scenario','gas_units','gwei','eur_per_eth','estimated_eur'],rows)
annual=[]
for label,n in [('Daily',365),('Hourly',8760),('15-minute',35040)]:
 for env,op,s,g,x,fx,c in rows:
  if op=='issuance': annual.append([label,n,env,s,c,n*c])
write('annual_cost.csv',['granularity','certificates_per_year','environment','scenario','eur_per_issuance','annual_eur'],annual)
fig,ax=plt.subplots(figsize=(7.5,4.5))
for s in sc:
 ax.plot(['Daily','Hourly','15-minute'],[r[-1] for r in annual if r[2]=='Ethereum mainnet local gas proxy' and r[3]==s],marker='o',label='Ethereum '+s)
ax.plot(['Daily','Hourly','15-minute'],[r[-1] for r in annual if r[2]=='Base mainnet execution only'],marker='s',linestyle='--',label='Base execution only')
ax.set_yscale('log');ax.set_ylabel('Annual issuance cost (EUR, log scale)');ax.set_xlabel('Batch granularity');ax.grid(axis='y',alpha=.25);ax.legend();fig.tight_layout()
for ext in ['png','svg']: fig.savefig(p/f'annual_cost_sensitivity.{ext}',dpi=300)
