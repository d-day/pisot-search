from replay import *
import csv
def run():
 with open('frontier.csv','w',newline='') as file:
  w=csv.writer(file);w.writerow('t mode L first_mass_positive last_trivial allowed_A1'.split())
  for t in (12,13,14,15,16):
   for m in ('B1','A1B0'):
    for L in (5,6,7):
     start=L*L//2+(1 if m=='B1' else 2)*L+1
     keep=[]
     for a in range(start,2*t*L+1):
      if any(any(all(z>=w[1]*(4*a+s[1])**2//(16*L*L) for z,w,s in forms(t,b,L,a,f)) for f in (0,1)) for b in (['A1','B0'] if m=='A1B0' else [m])):keep.append(a)
      else:prove(t,m,(L,a),0,48)
     w.writerow([t,m,L,start,2*t*L,' '.join(map(str,keep))])
if __name__=='__main__':run()

