from replay import *
import csv
LABEL=['known','walk48','terminal48','predict48','predict160','pivot48','pivot512','A2mask','joint','sites3457']
def run():
 z=zipfile.ZipFile('pack.zip')
 groups=list(load('fast.tsv'))+list(load('positive.tsv'))+list(load('pivot.tsv'))+list(load('extra.tsv'))
 assert len(groups)==648
 out=open('scores.csv','w',newline='');w=csv.writer(out)
 w.writerow('task j unknowns filter plain_n plain_cut plain_pct weighted_n weighted_cut depth_pct se_pp total_saved_pct top_threshold top_depth_pct top_saved_pct cpu_us pps_us break_even_us q_lines ht_saved'.split())
 for s in json.loads(z.read('summary.json')):
  name=s['task'];t=s['t'];data={}
  for i,row in enumerate(z.open(name+'.jsonl')):
   r=json.loads(row);data.setdefault((r['unknowns'],r['sample']),{})[i]=(r['subtree_nodes'],r['incl_prob'],r['subtree_solutions'])
  g={(u,v,l):(c,n,ids) for task,u,v,l,cap,n,c,ids in groups if task==name}
  for line in open(name+'.proj'):
   u,v,l,n,sec,ids=json.loads(line);assert len(ids)==len(set(ids))
   g[u,v,l+8]=sec*1e6/n,n,set(ids)
  for u in range(8,3,-1):
   j=t-u;d=s['depths'][str(j)]
   a,b=('all','all') if u==8 else ('uniform','pps')
   uniform=data[u,a];weighted=data[u,b]
   threshold=sorted(x[0] for x in uniform.values())[9*len(uniform)//10]
   big=sum(v/p for v,p,q in weighted.values() if v>=threshold)
   for k,label in enumerate(LABEL):
    if (u,a,k) not in g:
     assert k>=8 and 2*j+1<t
     continue
    time,n,plain=g[u,a,k];ptime,m,ids=g[u,b,k]
    assert n==len(uniform) and m==len(weighted) and plain<=uniform.keys() and ids<=weighted.keys()
    sub=[weighted[i] for i in ids];ht=sum(v/p for v,p,q in sub)
    save=sum((v-1)/p for v,p,q in sub)
    se=math.sqrt(sum((1-p)*(v/p)**2 for v,p,q in sub))
    top=sum(v/p for v,p,q in sub if v>=threshold)
    qlines=sum(weighted[i][2] for i in ids)+ (sum(uniform[i][2] for i in plain) if a!=b else 0)
    row=[name,j,u,label,n,len(plain),100*len(plain)/n,m,len(ids),100*ht/d['subtree_nodes'],100*se/d['subtree_nodes'],100*save/s['nodes_total'],threshold,100*top/big if big else '',100*sum((v-1)/p for v,p,q in sub if v>=threshold)/s['nodes_total'],time,ptime,10*save/d['prefixes'],qlines,round(save)]
    w.writerow([round(x,4) if type(x)==float else x for x in row])
 out.close()
if __name__=='__main__':run()
