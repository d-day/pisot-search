import tempfile
import unittest
import time
from pathlib import Path
from engine import Fleet


class Fake:
    def __init__(self):
        self.calls=[]
        self.stopped=set()
        self.bad=set()
        self.cost=1

    def power(self,k):
        return 'stopped' if k in self.stopped else 'running'

    def feed(self,k):
        if k in self.bad:
            raise TimeoutError
        return dict(updated_ts=time.time()-2,cum_usd=self.cost,active_tasks=[1],
                    completed_tasks=1,active_nodes=100)

    def action(self,k,op):
        self.calls.append((k,op))
        if k=='bad':
            raise TimeoutError


class TestFleet(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.cfg=dict(enabled=True,limit=36,nodes={k:{'cap':8} for k in ['GCP','bad','E2','W2']})
        self.c=Fake()
        self.f=Fleet(self.cfg,self.c,Path(t.name)/'state.json')
        self.f.tick()

    def test_readonly(self):
        self.cfg['enabled']=False
        with self.assertRaises(ValueError):
            self.f.command('stop-all')
        self.assertFalse(self.c.calls)

    def test_stop_latches_and_continues(self):
        self.f.command('arm')
        self.f.command('stop-all')
        self.assertEqual(len(self.c.calls),4)
        new=Fleet(self.cfg,self.c,self.f.path)
        self.assertFalse(new.state['watch'])
        self.assertTrue(all(s['mode']=='paused' for s in new.state['nodes'].values()))

    def test_interruption(self):
        self.f.command('manage','GCP')
        self.f.command('arm')
        self.c.stopped.add('GCP')
        self.c.bad.add('W2')
        self.f.tick()
        self.assertFalse(self.c.calls)
        self.c.bad.clear()
        self.f.tick()
        self.f.tick()
        self.assertEqual(self.c.calls,[('GCP','start')])

    def test_budget(self):
        self.f.command('manage','GCP')
        self.f.command('budget','fleet',4)
        self.f.tick()
        self.assertEqual(self.c.calls,[('GCP','stop')])

    def test_pause_survives_watch(self):
        self.f.command('arm')
        self.f.command('pause','W2')
        self.c.stopped.add('W2')
        self.f.tick()
        self.assertEqual(self.c.calls,[('W2','stop')])

    def test_invalid_spend(self):
        self.c.cost=float('nan')
        self.f.tick()
        self.assertFalse(self.f.startable('GCP'))
        with self.assertRaises(ValueError):
            self.f.command('resume','GCP')

    def test_finished(self):
        self.f.command('manage','GCP')
        self.f.command('arm')
        self.c.stopped.add('GCP')
        feed=self.c.feed
        self.c.feed=lambda k:dict(feed(k),active_tasks=[])
        self.f.tick()
        self.assertFalse(self.c.calls)


if __name__=='__main__':
    unittest.main()
