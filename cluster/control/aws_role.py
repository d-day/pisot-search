"""Run once in AWS CloudShell. No permanent AWS credentials on the VM."""
import boto3
import json
import os
import re
from pathlib import Path

account=boto3.client('sts').get_caller_identity()['Account']
name='PisotOrchestrator'
arn=f'arn:aws:iam::{account}:role/{name}'
uid=input('Google service account numeric ID: ').strip()
if not re.fullmatch('[0-9]{15,25}',uid):
    raise SystemExit('Invalid ID')
resources=[]
# Instance IDs live in the private watchdog config, not in the public repo.
cfg=Path(os.environ.get('PISOT_WATCHDOG_ENV',Path.home()/'.config/pisot/watchdog.env'))
if not cfg.exists():
    raise SystemExit(f'Missing {cfg}: copy cluster/watchdog.env.example there and fill it in')
source=cfg.read_text()
for region,instance in re.findall(r'"(us-[a-z]+-\d):(i-[0-9a-f]+):',source):
    target=input(f'{region} [{instance}]: ').strip() or instance
    if not re.fullmatch('i-[0-9a-f]+',target):
        raise SystemExit('Invalid instance')
    boto3.client('ec2',region_name=region).describe_instances(InstanceIds=[target])
    resources.append(f'arn:aws:ec2:{region}:{account}:instance/{target}')
if len(resources)!=3:
    raise SystemExit('Expected exactly three workers')
trust={'Version':'2012-10-17','Statement':[{'Effect':'Allow',
    'Principal':{'Federated':'accounts.google.com'},'Action':'sts:AssumeRoleWithWebIdentity',
    'Condition':{'StringEquals':{'accounts.google.com:sub':uid,
        'accounts.google.com:aud':uid,'accounts.google.com:oaud':arn}}}]}
policy={'Version':'2012-10-17','Statement':[
    {'Effect':'Allow','Action':'ec2:DescribeInstances','Resource':'*'},
    {'Effect':'Allow','Action':['ec2:StartInstances','ec2:StopInstances','ec2:RebootInstances'],
     'Resource':resources}]}
print(arn,resources)
if input('Type CREATE to grant access: ')!='CREATE':
    raise SystemExit()
iam=boto3.client('iam')
iam.create_role(RoleName=name,AssumeRolePolicyDocument=json.dumps(trust))
iam.put_role_policy(RoleName=name,PolicyName='WorkerPower',PolicyDocument=json.dumps(policy))
print('Role ARN:',arn)
