"""One process on a dedicated Debian VM behind Caddy."""
import json
import secrets
import threading
import time
from datetime import timedelta
from pathlib import Path

import boto3
import requests
from flask import Flask, abort, jsonify, request, session, render_template
from google.auth.transport.requests import Request
from google.oauth2 import id_token
from engine import Fleet

cfg=json.loads(Path('/etc/pisot/control.json').read_text())
origin='https://'+cfg['host']
app=Flask(__name__)
app.config.update(SECRET_KEY=cfg['secret'], SESSION_COOKIE_NAME='__Host-pisot',
                  SESSION_COOKIE_SECURE=True, SESSION_COOKIE_HTTPONLY=True,
                  SESSION_COOKIE_SAMESITE='Lax', PERMANENT_SESSION_LIFETIME=timedelta(hours=4),
                  MAX_CONTENT_LENGTH=16384)
lock=threading.Lock()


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


@app.after_request
def headers(r):
    r.headers.update({'Cache-Control':'no-store','X-Frame-Options':'DENY',
                      'Referrer-Policy':'strict-origin-when-cross-origin',
                      'X-Content-Type-Options':'nosniff'})
    return r


@app.before_request
def gate():
    if request.host != cfg['host']:
        abort(400)
    if request.method=='POST' and (request.headers.get('Origin')!=origin or not request.is_json):
        abort(403)
    if request.path not in ('/','/login'):
        if session.get('email')!=cfg['email']:
            abort(401)
        if request.method=='POST' and request.headers.get('X-CSRF')!=session.get('csrf'):
            abort(403)


@app.get('/')
def panel():
    if session.get('email')!=cfg['email']:
        session['nonce']=secrets.token_urlsafe()
        return render_template('login.html',client=cfg['client'],nonce=session['nonce'])
    return render_template('panel.html',csrf=session['csrf'])


@app.post('/login')
def login():
    nonce=session.pop('nonce',None)
    try:
        claims=id_token.verify_oauth2_token(request.json['credential'],Request(),cfg['client'])
    except Exception:
        abort(403)
    if not (nonce and claims.get('nonce')==nonce and claims.get('email_verified') is True
            and claims.get('email','').lower()==cfg['email']):
        abort(403)
    session.clear()
    session.permanent=True
    session.update(email=cfg['email'],csrf=secrets.token_urlsafe())
    return jsonify(ok=True)


@app.get('/state')
def state():
    with lock:
        return jsonify(**fleet.state,view=fleet.view,enabled=cfg['enabled'])


@app.post('/action')
def action():
    body=request.json
    if body.get('op')=='logout':
        session.clear()
        return jsonify(ok=True)
    with lock:
        try:
            ok=fleet.command(body.get('op'),body.get('key',''),body.get('amount'))
        except ValueError as exc:
            return jsonify(error=str(exc)),400
        if ok is False:
            return jsonify(error='Provider rejected request. Check activity.'),502
    return jsonify(ok=True)


def loop():
    previous=None
    while True:
        try:
            with lock:
                fleet.tick()
                latest=fleet.state['log'][:1]
            if latest and latest!=previous and cfg.get('alert_url'):
                previous=latest
                requests.post(cfg['alert_url'],data=latest[0][1].encode(),timeout=5,
                              allow_redirects=False).raise_for_status()
        except Exception as exc:
            print('Tick failed',type(exc).__name__,flush=True)
        time.sleep(30)


if __name__=='__main__':
    from waitress import serve
    threading.Thread(target=loop,daemon=True).start()
    serve(app,host='127.0.0.1',port=8080)
