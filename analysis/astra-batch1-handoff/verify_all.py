from pathlib import Path
import sys,hashlib,subprocess,csv,json
if not __debug__:raise RuntimeError('RETAIN')
def main():
 for line in Path('SHA256SUMS').read_text().splitlines():
  h,p=line.split('  ')
  assert hashlib.sha256(Path(p).read_bytes()).hexdigest()==h,p
 if sys.argv[1:]==['--integrity']:
  print('Integrity only. RETAIN until mathematical replay.')
  return
 assert not sys.argv[1:]
 for p in ['replay.py','auditproj.py','auditextra.py','check.py','frontier.py','report.py','delta.py']:
  expected={f:list(csv.reader(open(f))) for f in {'frontier.py':['frontier.csv'],'report.py':['scores.csv'],'delta.py':['increment.csv']}.get(p,[])}
  subprocess.run([sys.executable,p],check=True)
  for f,rows in expected.items():
   assert list(csv.reader(open(f)))==rows,f
 print('PASS batch 1 exclusions and prior replay')
if __name__=='__main__':
 try:main()
 except BaseException:
  print('RETAIN: incomplete or failed replay',file=sys.stderr)
  raise
