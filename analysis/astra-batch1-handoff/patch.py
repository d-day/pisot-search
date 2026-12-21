from pathlib import Path
s=Path('Walk.cs').read_text()
s=s.replace(' bool unstable(){',Path('predictor.txt').read_text()+'\n bool unstable(){')
s=s.replace('C[k]=v;A[k]=a;', 'C[k]=v;A[k]=a; if(stage>=3 && !psd(k))continue;')
s=s.replace('foreach(var b in input.cases){','if(stage>=3){E[0]=n*Q;for(int i=1;i<=j;i++)if(!psd(i))return true;}\n   foreach(var b in input.cases){')
s=s.replace('if(Math.Abs(v)>n*P[k] || (budget','if(Math.Abs(v)>n*P[k] || (stage>=3 && !psd(k)) || (budget')
s=s.replace('new[]{0,1,2}','new[]{3,4}').replace('int cap=48;', 'int cap=level==3?48:160;').replace('fast.tsv','positive.tsv')
Path('Positive.cs').write_text(s)
