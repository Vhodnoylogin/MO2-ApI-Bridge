# -*- coding: utf-8 -*-
"""Qt modal snapshots in an offscreen application with no live MO2."""
from concurrent.futures import ThreadPoolExecutor
from importlib import import_module
import os
import sys
import unittest
from unittest.mock import patch

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common

modalui = import_module(common.NAME + '.modalui')
try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import (QApplication, QDialog, QDialogButtonBox, QGroupBox,
                                 QLabel, QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit,
                                 QPushButton, QScrollArea, QTextBrowser, QTextEdit,
                                 QToolButton, QVBoxLayout, QWidget)
except ImportError:
    QApplication = None


class ModalUnavailableTests(unittest.TestCase):
    def test_no_qt_is_unavailable(self):
        with patch.object(modalui, 'QApplication', None):
            self.assertEqual(modalui.inspect_modals(),
                             {'status': 'unavailable', 'reason': 'qt-unavailable',
                              'dialogs': []})


@unittest.skipIf(QApplication is None, 'PyQt6')
class ModalSnapshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        self.main = QMainWindow()
        self.main.setCentralWidget(QLabel('Main window content'))
        self.main.show()
        self.addCleanup(self.main.close)

    def show(self, window, name, modality):
        window.setObjectName(name)
        window.setWindowModality(modality)
        window.show()
        self.addCleanup(window.close)
        self.app.processEvents()
        return window

    def test_no_app_and_worker_calls_are_unavailable(self):
        with patch.object(QApplication, 'instance', return_value=None):
            self.assertEqual(modalui.inspect_modals()['reason'], 'application-unavailable')
        with ThreadPoolExecutor(max_workers=1) as executor:
            result = executor.submit(modalui.inspect_modals).result(timeout=3)
        self.assertEqual(result, {'status': 'unavailable', 'reason': 'wrong-thread',
                                  'dialogs': []})

    def test_main_modeless_and_hidden_modal_are_excluded(self):
        self.show(QDialog(self.main), 'modeless', Qt.WindowModality.NonModal)
        hidden = QDialog(self.main)
        hidden.setModal(True)
        self.assertEqual(modalui.inspect_modals(),
                         {'status': 'ok', 'reason': None, 'dialogs': []})

    def test_message_box_text_button_states_and_expanded_details(self):
        standard = QMessageBox.StandardButton
        message = ('<b>Требуется вход</b> &amp; '
                   '<a href="https://example.invalid/?token=not-displayed">повтор</a>')
        window = QMessageBox(QMessageBox.Icon.Warning, 'Nexus error', message,
                             standard.Retry | standard.Cancel, self.main)
        window.setInformativeText('Check your account session.')
        window.setDetailedText('Diagnostic details after expansion.')
        retry = window.button(standard.Retry)
        retry.setObjectName('retryDownload')
        retry.setEnabled(False)
        self.show(window, 'nexusError', Qt.WindowModality.ApplicationModal)
        original_window_handle = window.windowHandle()
        with patch.object(QWidget, 'winId', side_effect=AssertionError('handle forced')):
            dialogs = modalui.inspect_modals()['dialogs']
        self.assertEqual(len(dialogs), 1)
        dialog = dialogs[0]
        native = window.effectiveWinId()
        self.assertEqual(dialog['id'], (int(native) or None) if native else None)
        self.assertEqual(window.windowHandle(), original_window_handle)
        self.assertEqual((dialog['className'], dialog['objectName'], dialog['title'],
                          dialog['modality'], dialog['active']),
                         ('QMessageBox', 'nexusError', 'Nexus error', 'ApplicationModal', True))
        self.assertCountEqual(dialog['text'], ['Требуется вход & повтор',
                                               'Check your account session.'])
        self.assertNotIn('token=', repr(dialog))
        by_standard = {b['standardButton']: b for b in dialog['buttons']}
        self.assertEqual(by_standard['Retry'],
                         {'className': 'QPushButton', 'objectName': 'retryDownload',
                          'text': retry.text(), 'visible': True, 'enabled': False,
                          'role': 'AcceptRole', 'standardButton': 'Retry'})
        self.assertTrue(by_standard['Cancel']['enabled'])
        self.assertTrue(window.isVisible())
        self.assertIs(self.app.activeModalWidget(), window)

        details_switch = next(b for b in window.buttons()
                              if window.standardButton(b) == standard.NoButton)
        details_switch.click()
        self.app.processEvents()
        self.assertIn('Diagnostic details after expansion.',
                      modalui.inspect_modals()['dialogs'][0]['text'])

    def test_unknown_modal_omits_editable_hidden_and_clipped_controls(self):
        class CustomModal(QWidget):
            pass

        modal = CustomModal(self.main, Qt.WindowType.Dialog)
        modal.setWindowTitle('Unrecognized dialog')
        layout = QVBoxLayout(modal)
        layout.addWidget(QLabel('General warning'))
        group = QGroupBox('Additional info')
        layout.addWidget(group)
        password = QLineEdit('Password field value')
        password.setEchoMode(QLineEdit.EchoMode.Password)
        layout.addWidget(password)
        editor = QTextEdit('Editable text value')
        layout.addWidget(editor)
        browser = QTextBrowser()
        browser.setHtml('<a href="#token=hidden-path">Read-only explanation</a>')
        layout.addWidget(browser)
        hidden_label = QLabel('Hidden label text')
        layout.addWidget(hidden_label)
        hidden_label.hide()
        hidden_button = QPushButton('Unavailable choice')
        layout.addWidget(hidden_button)
        hidden_button.hide()
        scroll_area = QScrollArea()
        scroll_area.setFixedHeight(50)
        content = QWidget()
        content.resize(120, 240)
        outside_view = QLabel('Clipped label text', content)
        outside_view.move(0, 150)
        scroll_area.setWidget(content)
        layout.addWidget(scroll_area)

        unavailable = QPushButton('Acknowledge')
        unavailable.setObjectName('acknowledge')
        unavailable.setEnabled(False)
        layout.addWidget(unavailable)
        help_button = QToolButton()
        help_button.setText('Help')
        layout.addWidget(help_button)
        box = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        layout.addWidget(box)
        clicks = []
        help_button.clicked.connect(lambda checked: clicks.append(checked))

        self.show(modal, 'custom', Qt.WindowModality.WindowModal)
        dialog, = modalui.inspect_modals()['dialogs']
        self.assertEqual(dialog['className'], 'CustomModal')
        self.assertEqual(dialog['title'], 'Unrecognized dialog')
        self.assertEqual(dialog['modality'], 'WindowModal')
        self.assertCountEqual(dialog['text'],
                              ['General warning', 'Additional info', 'Read-only explanation'])
        self.assertEqual(len(dialog['buttons']), 3)
        choices = {b['text']: b for b in dialog['buttons']}
        self.assertFalse(choices['Acknowledge']['enabled'])
        self.assertIsNone(choices['Acknowledge']['role'])
        self.assertIsNone(choices['Acknowledge']['standardButton'])
        self.assertEqual(choices['Help']['className'], 'QToolButton')
        close = box.button(QDialogButtonBox.StandardButton.Close)
        self.assertEqual(choices[close.text()]['standardButton'], 'Close')
        self.assertEqual(choices[close.text()]['role'], 'RejectRole')
        self.assertEqual(clicks, [])

    def test_nested_modals_keep_separate_content_and_active_state(self):
        outer = QDialog(self.main)
        QVBoxLayout(outer).addWidget(QLabel('Parent prompt'))
        self.show(outer, 'outer', Qt.WindowModality.ApplicationModal)
        inner = QDialog(outer)
        QVBoxLayout(inner).addWidget(QPushButton('Nested action'))
        self.show(inner, 'inner', Qt.WindowModality.WindowModal)
        top, parent = modalui.inspect_modals()['dialogs']
        self.assertEqual((top['objectName'], top['active'], top['text']), ('inner', True, []))
        self.assertEqual(top['buttons'][0]['text'], 'Nested action')
        self.assertEqual((parent['objectName'], parent['active'], parent['text']),
                         ('outer', False, ['Parent prompt']))
        self.assertEqual(parent['buttons'], [])
        inner.close()
        self.app.processEvents()
        parent, = modalui.inspect_modals()['dialogs']
        self.assertTrue(parent['active'])

    def test_regular_qt_editors_expose_only_read_only_dialog_text(self):
        window = QDialog(self.main)
        layout = QVBoxLayout(window)
        for editor_type in (QTextEdit, QPlainTextEdit):
            display = editor_type()
            display.setPlainText('Visible ' + editor_type.__name__ + ' message')
            display.setReadOnly(True)
            layout.addWidget(display)
            editable = editor_type()
            editable.setPlainText('Editable ' + editor_type.__name__ + ' value')
            layout.addWidget(editable)
        self.show(window, 'textDisplay', Qt.WindowModality.ApplicationModal)
        dialog, = modalui.inspect_modals()['dialogs']
        self.assertCountEqual(dialog['text'], ['Visible QTextEdit message',
                                               'Visible QPlainTextEdit message'])

    def test_window_without_existing_handle_still_returns_qt_metadata(self):
        window = self.show(QDialog(self.main), 'pending', Qt.WindowModality.ApplicationModal)
        with (patch.object(QWidget, 'windowHandle', return_value=None),
              patch.object(QWidget, 'effectiveWinId',
                           side_effect=AssertionError('ancestor handle requested'))):
            dialog, = modalui.inspect_modals()['dialogs']
        self.assertIsNone(dialog['id'])
        self.assertEqual(dialog['objectName'], window.objectName())


if __name__ == '__main__':
    unittest.main()
