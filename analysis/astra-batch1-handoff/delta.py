from report import *
def deltas():
 z=zipfile.ZipFile('pack.zip')
 groups=[r for path in ['fast.tsv','positive.tsv','pivot.tsv','extra.tsv'] for r in load(path)]
 with open('increment.csv','w',newline='') as out:
  w=csv.writer(out);w.writerow('task j baseline add_on additional_total_saved_pct additional_plain_pct'.split())
  for s in json.loads(z.read('summary.json')):
   name=s['task'];g={(u,v,l):ids for task,u,v,l,cap,n,c,ids in groups if task==name}
   for line in open(name+'.proj'):
    u,v,l,n,sec,ids=json.loads(line);g[u,v,l+8]=set(ids)
   data={};counts=collections.Counter()
   for i,line in enumerate(z.open(name+'.jsonl')):
    r=json.loads(line);data[i]=(r['subtree_nodes']-1)/r['incl_prob'];counts[r['unknowns'],r['sample']]+=1
   for u in range(8,3,-1):
    a,b=('all','all') if u==8 else ('uniform','pps')
    for k,l in [(0,1),(1,2),(1,3),(3,4),(1,7),(1,8),(1,9),(8,9),(5,6)]:
     if (u,b,l) not in g:continue
     added=sum(data[i] for i in g[u,b,l]-g[u,b,k])
     w.writerow([name,s['t']-u,LABEL[k],LABEL[l],round(added*100/s['nodes_total'],5),round(100*len(g[u,a,l]-g[u,a,k])/counts[u,a],5)])
if __name__=='__main__':deltas()
