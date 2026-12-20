import json
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import MagicMock

from mailbox_gcs import Mailbox


class TestMailbox(unittest.TestCase):
    def setUp(self):
        self.fleet = MagicMock(nodes={'GCP':{}})
        self.bucket = MagicMock()
        self.box = Mailbox(self.fleet, self.bucket)
        self.objects = {}
        self.bucket.get_blob.side_effect = lambda name,**kw:self.objects.get(name)

    def submit(self, **fields):
        ticket = self.box.ticket
        body = dict(ticket=ticket, issued=time.time(), op='pause', key='GCP', amount=None)
        body.update(fields)
        obj = MagicMock(size=100, content_encoding=None, time_created=datetime.now(timezone.utc))
        obj.download_as_bytes.return_value = json.dumps(body).encode()
        self.objects['commands/'+ticket] = obj
        return obj

    def test_once_including_restart(self):
        self.submit()
        self.assertTrue(self.box.poll())
        self.assertFalse(self.box.poll())
        self.assertFalse(Mailbox(self.fleet,self.bucket).poll())
        self.fleet.command.assert_called_once_with('pause','GCP',None)

    def test_expired_wrong_ticket_and_bad_payload(self):
        for fields in [{'issued':time.time()-121},{'ticket':'old'},{'op':'exec'},
                       {'key':'other'},{'op':'budget','amount':float('nan')}]:
            self.submit(**fields)
            self.box.poll()
        self.submit().size=2048
        self.box.poll()
        self.fleet.command.assert_not_called()

    def test_download_error_preserves_slot(self):
        obj=self.submit()
        ticket=self.box.ticket
        obj.download_as_bytes.side_effect=TimeoutError
        with self.assertRaises(TimeoutError):
            self.box.poll()
        self.assertEqual(ticket,self.box.ticket)
        self.fleet.command.assert_not_called()

    def test_provider_failure_not_replayed(self):
        self.submit()
        self.fleet.command.side_effect=RuntimeError
        self.box.poll()
        self.assertIn('Uncertain',self.box.receipt['status'])
        self.assertFalse(self.box.poll())
        self.assertEqual(self.fleet.command.call_count,1)


if __name__=='__main__':
    unittest.main()
