"""Real Qt controls for the menu tool, without a running manager or a game."""
from importlib import import_module
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fake_mo2
fake_mo2.install()
import common

try:
    from PyQt6.QtWidgets import QApplication
except ImportError:
    raise SystemExit(77)

pkg = common.import_package()
plugin = import_module(common.NAME + '.plugin')
ui = import_module(common.NAME + '.research_ui')
jobs = import_module(common.NAME + '.research_jobs')


class Menu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        pkg.i18n.set_language('en')
        self.bridge = plugin.MO2ApIBridge()
        self.tool = plugin.ResearchTool(self.bridge)
        self.svc = self.bridge._svc = Mock()
        self.svc.o.profile().name.return_value = 'Test <b>profile</b>'
        self.svc.research_status.return_value = dict(terminal=True, state='idle')
        self.svc.research_start.return_value = dict(id='a' * 32)

    def tearDown(self):
        if self.tool._dialog is not None:
            self.tool._dialog.close()
        self.app.processEvents()

    def test_registration_depends_on_extension(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(jobs, 'ROOT', Path(temp)), \
                patch.object(sys.modules['mobase'], 'IPluginInstallerSimple', object, create=True):
            self.assertEqual(len(pkg.createPlugins()), 2)
            (Path(temp) / 'manifest.json').write_text('{}')
            bridge, installer, tool = pkg.createPlugins()
            self.assertEqual(tool.master(), bridge.name())
            self.assertEqual(len({p.name() for p in (bridge, installer, tool)}), 3)
            self.assertIs(tool._bridge, bridge)
            self.assertFalse(tool.icon().isNull())
            self.assertTrue(tool.init(Mock()))
            self.assertIn('Research', tool.displayName())

    def test_repeated_clicks_and_close_target_only_own_job(self):
        self.tool.display()
        dialog = self.tool._dialog
        self.assertFalse(dialog.isModal())
        self.assertTrue(dialog.timer.isActive())
        self.tool.display()
        self.assertIs(self.tool._dialog, dialog)
        profile = self.svc.o.profile().name()
        self.svc.research_start.assert_called_once_with(dict(mode='compatibility', profile=profile,
                                                             expectedProfile=profile))
        dialog.close()
        self.svc.research_cancel.assert_called_once_with({'id': 'a' * 32})
        self.assertIsNone(self.tool._dialog)

    def test_busy_or_stopped_bridge_does_not_start_or_cancel_an_agent_job(self):
        self.svc.research_status.return_value = dict(terminal=False, state='running', id='agent')
        self.tool.display()
        dialog = self.tool._dialog
        self.assertEqual(dialog.status.text(), ui.t('research.busy'))
        self.bridge._svc = None
        dialog.action.click()
        self.assertEqual(dialog.status.text(), ui.t('research.offline'))
        dialog.close()
        self.svc.research_start.assert_not_called()
        self.svc.research_cancel.assert_not_called()

    def test_no_report_after_server_restart_or_failure(self):
        self.tool.display()
        dialog = self.tool._dialog
        self.bridge._svc = Mock()
        dialog.poll()
        self.assertFalse(dialog.timer.isActive())
        self.bridge._svc.research_status.assert_not_called()
        self.bridge._svc = self.svc
        for state in ('failed', 'timedOut', 'cancelled'):
            dialog.action.click()
            self.svc.research_status.return_value = dict(terminal=True, state=state, error='profile changed')
            dialog.poll()
            self.assertFalse(dialog.copy.isEnabled())
            self.assertFalse(dialog.timer.isActive())
            self.assertTrue(dialog.status.text())

    def test_cancel_waits_for_terminal_state(self):
        self.tool.display()
        dialog = self.tool._dialog
        dialog.action.click()
        self.svc.research_cancel.assert_called_once_with({'id': 'a' * 32})
        self.svc.research_status.return_value = dict(terminal=False, state='cancelling')
        dialog.poll()
        self.assertFalse(dialog.action.isEnabled())
        self.svc.research_status.return_value = dict(terminal=True, state='cancelled')
        dialog.poll()
        self.assertTrue(dialog.action.isEnabled())
        self.assertIsNone(dialog.job)

    def test_full_evidence_search_distinguishes_matching_rows_and_resets_the_index(self):
        self.tool.display()
        dialog = self.tool._dialog
        rows = [dict(subject='Skyrim.esm', level='review', rule='fragment_entry_missing',
                     scriptClass=script, examples=[dict(form='ImprovedCompanionsBoogaloo.esp:' + form,
                                                        path=r'Meshes\Пример.NIF')])
                for script, form in [('other', '000100'), ('_icb_tif__0502e1c3', '02E1C3')]]
        report = dict(profiles=[dict(findings=rows, counts=dict(review=2), observed=dict(active=2))],
                      recommendations=dict(fragment_entry_missing='Check the expected entry'),
                      projectionIssues=[], readComplete=True)
        self.svc.research_status.return_value = dict(state='done', terminal=True, result=report)
        dialog.poll()
        self.assertEqual(dialog.count.text(), '2 / 2')
        for query in ('improvedcompanionsboogaloo.esp:02e1c3', '_ICB_TIF__0502E1C3'):
            dialog.search.setText(query)
            self.assertEqual(dialog.count.text(), '1 / 2')
            self.assertIn('02E1C3', dialog.table.currentItem().text(3))
            self.assertTrue(dialog.table.topLevelItem(0).isHidden())
        dialog.search.setText('meshes/пример.nif')
        self.assertEqual(dialog.count.text(), '2 / 2')
        dialog.level.setCurrentIndex(dialog.level.findData('error'))
        self.assertEqual(dialog.count.text(), '0 / 2')
        self.assertIsNone(dialog.table.currentItem())
        dialog.action.click()
        rows[1]['scriptClass'] = 'newclass'
        dialog.poll()
        dialog.search.setText('newclass')
        self.assertEqual(dialog.count.text(), '1 / 2')
        self.assertIn('newclass', dialog.details.toPlainText())

    def test_filters_evidence_clipboard_and_new_profile(self):
        pkg.i18n.set_language('ru')
        self.tool.display()
        dialog = self.tool._dialog
        findings = [dict(level='error', subject='Example.esp', rule='a', missing='X.esm'),
                    dict(level='risk', subject='Model.nif', rule='b', extra='line')]
        row = dict(findings=findings, counts=dict(error=1, risk=1), observed=dict(active=10))
        report = dict(readComplete=False, profiles=[row], recommendations=dict(a='Check X', b='See Y'),
                      projectionIssues=[dict(reason='unreadable')])
        self.svc.research_status.return_value = dict(terminal=True, state='done', result=report)
        dialog.poll()
        self.assertIn(ui.t('research.incomplete'), dialog.status.text())
        self.assertIn('X.esm', dialog.details.toPlainText())
        dialog.level.setCurrentIndex(dialog.level.findData('risk'))
        self.assertIn('See Y', dialog.details.toPlainText())
        dialog.search.setText('Unmatched')
        self.assertIsNone(dialog.table.currentItem())
        dialog.search.setText('MODEL')
        self.assertEqual(dialog.table.currentItem().text(1), 'Model.nif')
        with patch.object(ui, 'QApplication') as application:
            dialog.copy.click()
            self.assertEqual(json.loads(application.clipboard().setText.call_args.args[0]), report)
        self.svc.o.profile().name.return_value = 'Second'
        dialog.action.click()
        self.assertEqual(self.svc.research_start.call_args.args[0]['profile'], 'Second')
        self.assertEqual(dialog.table.topLevelItemCount(), 0)
        self.assertFalse(dialog.copy.isEnabled())
        self.assertFalse(dialog.details.toPlainText())

    def test_pg_search_narrows_the_model_selector_without_rewriting_the_report(self):
        pkg.i18n.set_language('ru')
        self.tool.display()
        dialog = self.tool._dialog
        winner = dict(source='Output', crc32=23)
        rows = [dict(path='meshes/a.nif', expectedOriginal=0, inputProvider=None, winnerProvider=winner,
                     originalMatches=[]),
                dict(path='meshes/b.nif', expectedOriginal=0x123ABCD0, winnerProvider=winner,
                     inputProvider=dict(source='Patch', archive='addon.bsa', crc32=5),
                     originalMatches=[dict(source='Old pine', relation='disabled', crc32=0x123ABCD0)])]
        profile = dict(counts=dict(risk=1), observed=dict(active=1),
                       generators=dict(readComplete=True, alternativesComplete=False,
                                       pg=dict(manifests=[dict(differences=rows)])),
                       findings=[dict(level='risk', rule='pg_original_changed', subject='Output',
                                      pgManifest=0, modelIndices=[0, 1])])
        report = dict(profiles=[profile], readComplete=True, projectionIssues=[],
                      recommendations={'pg_original_changed': 'Review'})
        original = json.dumps(report)
        self.svc.research_status.return_value = dict(terminal=True, state='done', result=report)
        dialog.poll()
        self.assertEqual(dialog.models.count(), 2)
        self.assertIn(ui.t('research.noSource'), dialog.details.toPlainText())
        self.assertIn(ui.t('research.partialMatches'), dialog.details.toPlainText())
        dialog.models.setCurrentIndex(1)
        for term in ('addon.bsa', 'Old pine', '123ABCD0', ui.t('research.disabled'), 'Output'):
            self.assertIn(term, dialog.details.toPlainText())
        for query in ('old PINE', '123abcd0', r'MESHES\b.nif'):
            dialog.search.setText(query)
            self.assertEqual(dialog.models.count(), 1)
            self.assertIn('b.nif', dialog.models.currentText())
        dialog.search.setText('absent')
        self.assertTrue(dialog.models.isHidden())
        dialog.search.setText('pg_original_changed')
        self.assertEqual(dialog.models.count(), 2)
        self.assertEqual(json.dumps(report), original)
        dialog.action.click()
        self.assertTrue(dialog.models.isHidden())
        self.assertEqual(dialog.models.count(), 0)


if __name__ == '__main__':
    unittest.main()
