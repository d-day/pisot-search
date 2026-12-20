"""Outbound only. Run exactly one systemd instance."""
import json
import time
from pathlib import Path

import boto3
import requests
from google.cloud import storage
from engine import Fleet
from mailbox_gcs import Mailbox

cfg=json.loads(Path('/etc/pisot/control.json').read_text())


class Cloud:
    def metadata(self,suffix,**params):
        r=requests.get('http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/'+suffix,
                       headers={'Metadata-Flavor':'Google'},params=params,timeout=3)
        r.raise_for_status()
        return r

    def feed(self,k):
        r=requests.get(cfg['nodes'][k]['url'],timeout=4,allow_redirects=False)
        r.raise_for_status()
        return r.json()

    def call(self,k,op):
        n=cfg['nodes'][k]
        if k=='GCP':
            token=self.metadata('token').json()['access_token']
            url='https://compute.googleapis.com/compute/v1/projects/{project}/zones/{zone}/instances/{vm}'.format(**n)
            if op:
                url+='/'+{'restart':'reset','start':'start','stop':'stop'}[op]
            r=requests.request('POST' if op else 'GET',url,headers={'Authorization':'Bearer '+token},timeout=8)
            r.raise_for_status()
            return r.json().get('status','').lower()
        from botocore import UNSIGNED
        from botocore.config import Config
        options=dict(connect_timeout=3,read_timeout=6,retries={'max_attempts':1})
        region=n['region']
        sts=boto3.client('sts',region_name=region,config=Config(signature_version=UNSIGNED,**options))
        jwt=self.metadata('identity',audience=cfg['role'],format='standard').text
        c=sts.assume_role_with_web_identity(RoleArn=cfg['role'],RoleSessionName='pisot-control',
            WebIdentityToken=jwt,DurationSeconds=900)['Credentials']
        ec=boto3.client('ec2',region_name=region,config=Config(**options),
            aws_access_key_id=c['AccessKeyId'],aws_secret_access_key=c['SecretAccessKey'],
            aws_session_token=c['SessionToken'])
        ids=[n['vm']]
        if op:
            return {'start':ec.start_instances,'stop':ec.stop_instances,
                    'restart':ec.reboot_instances}[op](InstanceIds=ids)
        return ec.describe_instances(InstanceIds=ids)['Reservations'][0]['Instances'][0]['State']['Name']

    def power(self,k):
        p=self.call(k,None)
        return 'stopped' if k=='GCP' and p=='terminated' else p

    def action(self,k,op):
        self.call(k,op)


fleet=Fleet(cfg,Cloud(),'/var/lib/pisot/control.json')


def loop():
    client = storage.Client(project=cfg['nodes']['GCP']['project'])
    box = Mailbox(fleet,client.bucket(cfg['bucket']))
    previous = None
    next_tick = 0
    while True:
        online = False
        try:
            changed = box.poll()
            online = True
            if changed:
                box.publish()
        except Exception as exc:
            online = False
            print('Queue unavailable', type(exc).__name__, flush=True)
        if time.monotonic() >= next_tick:
            try:
                fleet.tick(allow_recovery=online)
                box.publish()
                latest = fleet.state['log'][:1]
                if latest and latest != previous and cfg.get('alert_url'):
                    previous = latest
                    requests.post(cfg['alert_url'],data=latest[0][1].encode(),timeout=5,
                                  allow_redirects=False).raise_for_status()
            except Exception as exc:
                print('Tick failed',type(exc).__name__,flush=True)
            next_tick = time.monotonic()+30
        time.sleep(5)


if __name__=='__main__':
    loop()
