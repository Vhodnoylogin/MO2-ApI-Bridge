"""Transfer lifecycle driven by the same unfiltered Qt fixture used for installation."""
from importlib import import_module
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(__file__))
import test_native_adapter as adapter

if not adapter.QApplication:
    raise SystemExit(77)

activity = import_module(adapter.common.NAME + '.downloadactivity')
Services = import_module(adapter.common.NAME + '.services').Services


class Transfers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        adapter.NativeDownloadTests.setUpClass()

    def setUp(self):
        self.fx = adapter.NativeDownloadTests()
        self.fx.setUp()
        self.addCleanup(self.fx.tearDown)
        self.model = self.fx.model
        self.svc = Services(self.fx.organizer, lambda f, **_: f(), self.fx.temp.name)
        self.monitor = self.svc.ctx.downloads
        self.addCleanup(self.monitor.close)
        self.clock = 10000
        timer = patch.object(activity.channel, 'ticks', lambda: self.clock)
        timer.start()
        self.addCleanup(timer.stop)
        self.monitor.start(self.fx.window)

    def status(self, expected):
        row = self.monitor.snapshot()
        self.assertEqual(row['state'], expected, row)
        self.assertEqual(row['closeBlocked'], expected != 'idle')
        return row

    def change(self, status, first=0, last=1):
        self.model.status = status
        self.model.dataChanged.emit(self.model.index(first, 0), self.model.index(last, 7))

    def test_hidden_transfer_finalization_and_second_file(self):
        self.assertEqual(self.fx.proxy.rowCount(), 0)
        self.status('settling')
        self.clock += 2000
        self.monitor.refresh()
        start = self.status('idle')
        self.assertEqual(self.svc._events({})['downloadActivity'], start)
        self.fx.window.setEnabled(False)
        self.change('Pending')
        self.assertEqual(self.status('busy')['pending'], 2)
        self.change(None)
        seq = self.status('busy')['seq']
        self.change(None)
        self.assertEqual(self.status('busy')['seq'], seq)
        self.change('Downloaded', 0, 0)
        self.assertEqual(self.status('busy')['active'], 1)
        self.change('Fetching Info', 1, 1)
        self.status('busy')
        self.change('Downloaded')
        self.status('settling')
        self.clock += 1400
        self.change('Started')
        self.status('busy')
        self.change('Installed')
        self.clock += 2000
        self.monitor.refresh()
        last = self.status('idle')
        result = self.svc.events({'after': '0'})
        rows = [e for e in result['events'] if e['downloadActivity']['seq'] > start['seq']]
        self.assertEqual(sum(e['type'] == 'downloads.idle' for e in rows), 1)
        self.assertEqual(rows[-1]['downloadActivity'], last)
        self.assertEqual(self.fx.refresh_count, 0)

    def test_pause_failure_unknown_and_stale_are_not_success(self):
        for label, state in ((None, 'busy'), ('Pausing', 'busy'), ('Paused', 'paused'),
                             ('Canceling', 'busy'), ('Canceled', 'failed'), ('Error', 'failed'),
                             ('Unsupported', 'unknown'), ('Uninstalled', 'settling')):
            self.change(label)
            self.status(state)
        self.clock += 2000
        self.monitor.refresh()
        self.status('idle')
        self.clock += 5100
        self.assertEqual(self.status('unknown')['reason'], 'stale')
        self.monitor.refresh()
        self.status('settling')
        self.clock += 2000
        self.monitor.refresh()
        self.status('idle')
        self.svc.ctx.stopping = True
        self.monitor.close()
        self.change('Started')
        self.status('unknown')

    def test_reset_recheck_and_filtered_unsupported_model(self):
        self.model.beginResetModel()
        self.status('unknown')
        self.model.status = 'Started'
        self.model.endResetModel()
        self.status('busy')
        self.fx.view.setObjectName('wrong')
        self.monitor.refresh()
        self.status('unknown')
        self.fx.view.setObjectName('downloadView')
        self.model.status = None
        self.monitor.refresh()
        self.status('busy')

    def test_translations_and_collisions(self):
        tr = {'Pending': 'Ожидание', 'Installed': 'Установлен'}
        self.assertEqual(activity.labels(lambda _, text: tr.get(text, text))['Ожидание'], 'pending')
        self.assertEqual(activity.labels(lambda *_: 'ambiguous')['ambiguous'], 'unknown')

    @unittest.skipUnless(os.name == 'nt', 'Local Windows session')
    def test_pid_birth_and_snapshot_per_boot(self):
        row = self.monitor.snapshot()
        self.assertGreater(row['birth'], 0)
        self.assertEqual(row['pid'], os.getpid())
        self.assertEqual(row['serverBootId'], self.svc.ctx.boot_id)
        self.assertEqual(row['instanceId'], self.svc.ctx.instance_id)
        self.assertNotIn('path', str(row).lower())


if __name__ == '__main__':
    unittest.main()
