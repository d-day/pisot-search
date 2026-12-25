"""Apply the wider charge grid first, then test both signs on the same survivors."""
from tail import *

g=(0,4,8,12,16,20,24,28,32,40)
grid=[list(dict.fromkeys([*v,*((l,u) for l in g for u in g)])) for v in PICKS]
signs=[[Q(75,100),Q(85,100)],[Q(-30,100),Q(-16,100),Q(-43,100)]]

def conditional(t,A,mask,sign):
    for slope in signs[sign]:
        if not mask: break
        mask=tails(t,A,mask,grid,slope)[2]
    return mask

if __name__=='__main__':
    stats=defaultdict(lambda:[0]*10)
    for t,A,mask in json.load(open('sample.json')):
        row=stats[t,A[0]]
        row[0]+=1
        if mask:
            row[1]+=1
            a,b,c=tails(t,A,mask,grid)
            row[2]+=bool(a)
            row[3]+=bool(b)
            row[4]+=bool(c)
            row[5]+=bool(c&1)
            row[6]+=bool(c&2)
            pos=conditional(t,A,c,0)
            neg=conditional(t,A,c,1)
            row[7]+=bool(pos)
            row[8]+=bool(neg)
            row[9]+=bool(pos|neg)
    with open('combined.csv','w',newline='') as file:
        out=csv.writer(file)
        out.writerow(['t','L','sample','eight','real_tail','integer_y','unconditional','possible_nonfactor','possible_factor','positive_crossing','negative_crossing','either'])
        for (t,L),v in sorted(stats.items()):
            out.writerow([t,L,*v])
    for L in range(4,8):
        print(L,[sum(stats[t,L][i] for t in range(13,18)) for i in range(10)])
