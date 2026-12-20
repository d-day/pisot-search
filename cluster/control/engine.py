"""Single writer. Caller serializes commands and ticks."""
import json
import math
import os
import time
from pathlib import Path


def number(v):
    return type(v) in (int, float) and math.isfinite(v) and v >= 0


class Fleet:
    def __init__(self, cfg, cloud, path):
        self.cfg, self.cloud, self.path = cfg, cloud, Path(path)
        self.nodes = cfg['nodes']
        self.view = {}
        self.state = json.loads(self.path.read_text()) if self.path.exists() else {
            'watch': False, 'limit': cfg['limit'], 'log': [],
            'nodes': {k: dict(mode='observe', cap=v['cap'], spent=v.get('opening',0), tries=0,
                              start=0, progress=0, sig=None) for k,v in self.nodes.items()}}
        if set(self.state['nodes']) != set(self.nodes):
            raise ValueError('Review saved state before changing fleet membership')

    def save(self, event=None):
        if event:
            self.state['log'] = [[int(time.time()),event]] + self.state['log'][:29]
            print(event, flush=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.state, allow_nan=False))
        os.replace(tmp, self.path)

    def sample(self, k, now):
        s = self.state['nodes'][k]
        v = self.view[k] = dict(power='unknown', fresh=False, active=False, frozen=False)
        try:
            v['power'] = self.cloud.power(k)
            data = self.cloud.feed(k)
            stamp, cost = data['updated_ts'], data['cum_usd']
            tasks = data['active_tasks']
            if not (number(cost) and number(stamp) and isinstance(tasks,list)
                    and number(data['completed_tasks']) and number(data['active_nodes'])):
                return
            v.update(age=int(now-stamp), active=bool(tasks), count=len(tasks))
            if cost < s['spent'] or not 0 <= now-stamp <= 180:
                return
            s['spent'] = cost
            sig = [data['completed_tasks'],data['active_nodes']]
            if sig != s['sig']:
                s.update(sig=sig, progress=now)
            v.update(fresh=True, frozen=bool(tasks) and now-s['progress'] >= 600)
            if stamp > s['start'] and v['power']=='running' and tasks and not v['frozen']:
                if now-s['start'] > 900:
                    s['tries'] = 0
        except Exception as exc:
            v['error'] = type(exc).__name__

    def room(self,k):
        ns = self.state['nodes']
        return (ns[k]['spent'] < .95*ns[k]['cap'] and
                sum(n['spent'] for n in ns.values()) < .95*self.state['limit'])

    def act(self,k,op):
        self.save(k+' requested '+op)
        try:
            self.cloud.action(k,op)
        except Exception as exc:
            self.save(k+' failed '+op+' '+type(exc).__name__)
            return False
        self.save(k+' accepted '+op)
        self.view[k]['power']='transition'
        return True

    def startable(self,k):
        v = self.view[k]
        return (self.room(k) and all(x['fresh'] or
                (x['power']=='stopped' and self.state['nodes'][name]['mode']=='paused'
                 and self.state['nodes'][name]['sig'] is not None)
                for name,x in self.view.items()) and v['fresh'] and v['active'])

    def tick(self, allow_recovery=True):
        now = int(time.time())
        for k in self.nodes:
            self.sample(k,now)
        self.state['tick']=now
        self.save()
        if not self.cfg['enabled']:
            return
        for k,s in self.state['nodes'].items():
            v=self.view[k]
            warning = ('frozen' if v['frozen'] else 'unavailable' if not v['fresh']
                       and v['power']!='stopped' else 'retry limit' if s['tries']>=3
                       and v['power']=='stopped' else '')
            if warning != s.get('warning',''):
                s['warning']=warning
                self.save(k+' '+(warning or 'recovered'))
            if s['mode']=='observe':
                continue
            if not self.room(k) and s['mode']!='paused':
                s['mode']='paused'
                self.save(k+' budget guard')
            if s['mode']=='paused':
                if v['power']=='running':
                    self.act(k,'stop')
            elif (allow_recovery and self.state['watch'] and v['power']=='stopped' and self.startable(k)
                  and s['tries']<3 and now-s['start']>=120):
                s.update(start=now, tries=s['tries']+1)
                self.act(k,'start')

    def command(self,op,k='',amount=None):
        if not self.cfg['enabled']:
            raise ValueError('Read-only installation')
        ns=self.state['nodes']
        if op=='stop-all':
            self.state['watch']=False
            for s in ns.values():
                s['mode']='paused'
            self.save('Stop all latched')
            return all([self.act(name,'stop') for name in ns])
        if op in ('arm','disarm'):
            self.state['watch']=op=='arm'
        elif op=='budget' and number(amount) and amount>0:
            if k=='fleet':
                self.state['limit']=amount
            elif k in ns:
                ns[k]['cap']=amount
            else:
                raise ValueError('Unknown node')
        elif k in ns and op in ('pause','manage','resume','restart'):
            s=ns[k]
            if op=='pause':
                s['mode']='paused'
                self.save(k+' pause latched')
                return self.act(k,'stop')
            for name in ns:
                self.sample(name,int(time.time()))
            v=self.view[k]
            if op=='resume' and v['power']=='stopped':
                # Explicit cold boot requires a known budget snapshot. Never automatic.
                if not self.room(k) or any(n['sig'] is None and
                        not number(self.nodes[name].get('opening')) for name,n in ns.items()):
                    raise ValueError('Missing budget history or cap reached')
                s.update(mode='managed',start=int(time.time()),tries=1)
                return self.act(k,'start')
            if v['power']!='running' or not self.startable(k):
                raise ValueError('Check power, active work, freshness and budgets')
            s['mode']='managed'
            if op=='restart':
                return self.act(k,'restart')
        else:
            raise ValueError('Invalid command')
        self.save((k+' '+op+' '+str(amount or '')).strip())
