# -*- coding: utf-8 -*-
"""Read visible in-process Qt modal metadata on the application's GUI thread."""

try:
    from PyQt6.QtCore import QByteArray, QThread, Qt
    from PyQt6.QtGui import QTextDocument
    from PyQt6.QtWidgets import (QApplication, QDialogButtonBox, QGroupBox, QLabel,
                                 QMessageBox, QPushButton, QTextBrowser, QTextEdit,
                                 QToolButton, QWidget)
except ImportError:
    QApplication = None


if QApplication is not None:
    class _TextOnlyDocument(QTextDocument):
        def loadResource(self, resource_type, url):
            # Return an empty resource without opening local files or loading URLs.
            return QByteArray()


def _label_text(label):
    value = label.text()
    text_format = label.textFormat()
    if text_format == Qt.TextFormat.PlainText:
        return value
    if text_format == Qt.TextFormat.AutoText and not Qt.mightBeRichText(value):
        return value
    document = _TextOnlyDocument()
    if text_format == Qt.TextFormat.MarkdownText:
        document.setMarkdown(value)
    else:
        document.setHtml(value)
    return document.toPlainText().replace('\ufffc', '')


def _display_text(widget, window):
    if isinstance(widget, QLabel):
        return _label_text(widget)
    if isinstance(widget, QGroupBox):
        return widget.title()
    # QMessageBox details use a hidden read-only editor until expanded by the user.
    if (isinstance(widget, QTextBrowser)
            or (isinstance(window, QMessageBox) and isinstance(widget, QTextEdit))):
        if widget.isReadOnly():
            return widget.toPlainText().replace('\ufffc', '')
    return ''


def _button_snapshot(button, window):
    box = window if isinstance(window, QMessageBox) else button.parentWidget()
    role = standard = None
    if isinstance(box, (QMessageBox, QDialogButtonBox)):
        role = box.buttonRole(button).name
        standard = box.standardButton(button).name
    return {
        'className': button.metaObject().className(),
        'objectName': button.objectName(),
        'text': button.text(),
        'visible': True,
        'enabled': button.isEnabled(),
        'role': None if role == 'InvalidRole' else role,
        'standardButton': None if standard == 'NoButton' else standard,
    }


def _dialog_snapshot(window, active):
    # winId() can create a handle. Only report one already owned by this window.
    native_id = None
    if window.windowHandle() is not None:
        native_id = int(window.effectiveWinId() or 0) or None
    texts, buttons = [], []
    for widget in window.findChildren(QWidget):
        # Qt includes descendants of separately owned windows in findChildren().
        if (widget.window() is not window or not widget.isVisible()
                or widget.visibleRegion().isEmpty()):
            continue
        if isinstance(widget, (QPushButton, QToolButton)):
            buttons.append(_button_snapshot(widget, window))
        else:
            value = _display_text(widget, window).strip()
            if value:
                texts.append(value)
    return {
        'id': native_id,
        'className': window.metaObject().className(),
        'objectName': window.objectName(),
        'title': window.windowTitle(),
        'modality': window.windowModality().name,
        'active': window is active,
        'text': texts,
        'buttons': buttons,
    }


def _unavailable(reason):
    return {'status': 'unavailable', 'reason': reason, 'dialogs': []}


def inspect_modals():
    """Return a read-only snapshot of visible modal windows of this Qt application."""
    if QApplication is None:
        return _unavailable('qt-unavailable')
    app = QApplication.instance()
    if not isinstance(app, QApplication):
        return _unavailable('application-unavailable')
    if QThread.currentThread() != app.thread():
        return _unavailable('wrong-thread')
    active = app.activeModalWidget()
    windows = [window for window in app.topLevelWidgets()
               if window.isWindow() and window.isVisible() and window.isModal()]
    windows.sort(key=lambda window: window is not active)
    return {'status': 'ok', 'reason': None,
            'dialogs': [_dialog_snapshot(window, active) for window in windows]}
