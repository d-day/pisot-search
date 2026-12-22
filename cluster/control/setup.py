"""Run only on the dedicated controller, from a checkout of the repository."""
import json
import os
import re
from pathlib import Path

root=Path('/etc/pisot')
target=root/'control.json'
if target.exists():
    raise SystemExit('Existing configuration preserved. Edit it directly.')
os.umask(0o077)
def ask(label, pattern, default=''):
    value=input(label+(' ['+default+']' if default else '')+': ').strip() or default
    if not re.fullmatch(pattern,value):
        raise SystemExit('Invalid '+label)
    return value

bucket=ask('Private command bucket name',r'pisot-queue-[a-f0-9]{24}')
role=ask('AWS role ARN',r'arn:aws:iam::[0-9]{12}:role/[a-zA-Z0-9_+=,.@/-]+')
project=ask('GCP compute project ID',r'[a-z][a-z0-9-]+')
# VM names, instance IDs and feeds live in the private watchdog config, not in the public repo.
cfg=Path(os.environ.get('PISOT_WATCHDOG_ENV',Path.home()/'.config/pisot/watchdog.env'))
if not cfg.exists():
    raise SystemExit(f'Missing {cfg}: copy cluster/watchdog.env.example there and fill it in')
old=cfg.read_text()
def param(name):
    return re.search('^'+name+'="([^"]+)"',old,re.M)[1]
def feed(url):
    return ask('HTTPS status feed',r'https://[a-zA-Z0-9.-]+/[a-zA-Z0-9_./-]+',url)
nodes={'GCP':dict(project=project,zone=ask('Compute zone',r'[a-z0-9-]+',param('GCP_ZONE')),
    vm=ask('Google worker name',r'[a-z0-9-]+',param('GCP_VM')),url=feed(param('GCP_STATUS_URL')),cap=12)}
for tag,(region,vm,url) in zip(['AWS-E1','AWS-E2','AWS-W2'],re.findall(r'"(us-[a-z]+-\d):(i-[a-f0-9]+):(https://[^"]+?):[0-9.]+"',old),strict=True):
    nodes[tag]=dict(region=region,vm=ask(tag+' instance',r'i-[0-9a-f]+',vm),url=feed(url),cap=8)
for name,node in nodes.items():
    amount=input(name+' verified cumulative USD if offline (blank if unknown): ').strip()
    if amount:
        if not re.fullmatch(r'[0-9]+(?:[.][0-9]+)?',amount):
            raise SystemExit('Invalid spend')
        node['opening']=float(amount)
config=dict(bucket=bucket,
            role=role,nodes=nodes,enabled=False,limit=36)
target.write_text(json.dumps(config,indent=2))
print('Read only. Open https://d-day.github.io/pisot-search/control.html after publication.')
