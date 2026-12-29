"""Modeless view of a single compatibility job in the running Bridge."""
import json
from time import monotonic

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView,
                             QLabel, QLineEdit, QPlainTextEdit, QProgressBar, QPushButton,
                             QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from . import findingsearch
from .i18n import t


def _label(row):
    """Distinguish repeated subjects without changing the underlying report."""
    examples = row.get('examples')
    sample = examples[0] if isinstance(examples, list) and examples else None
    if isinstance(sample, dict):
        sample = sample.get('form') or sample.get('path') or sample.get('name')
    detail = row.get('scriptClass') or row.get('provider') or row.get('path')
    return ' · '.join(x for x in (sample, detail) if isinstance(x, str) and x)


class ProfileAnalysis(QDialog):
    def __init__(self, parent, service):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle(t('research.title'))
        self.resize(860, 550)
        self.service = service
        self.job = self.report = None
        self.search_cache = {}
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        self.finished.connect(self.cancel)

        layout = QVBoxLayout(self)
        self.identity, self.status = QLabel(), QLabel()
        for label in (self.identity, self.status):
            label.setTextFormat(Qt.TextFormat.PlainText)
            label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            label.setWordWrap(True)
            layout.addWidget(label)
        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        layout.addWidget(self.progress)

        filters = QHBoxLayout()
        self.level = QComboBox()
        self.search = QLineEdit()
        self.search.setPlaceholderText(t('research.search'))
        self.search.setClearButtonEnabled(True)
        filters.addWidget(self.level)
        filters.addWidget(self.search, 1)
        self.count = QLabel()
        filters.addWidget(self.count)
        layout.addLayout(filters)
        self.levels = {'error': t('research.error'), 'gap': t('research.gap'),
                       'risk': t('research.risk'), 'review': t('research.review')}
        self.level.addItem(t('research.all'))
        for key, name in self.levels.items():
            self.level.addItem(name, key)

        split = QSplitter(Qt.Orientation.Vertical)
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setAlternatingRowColors(True)
        self.table.setHeaderLabels([t('research.level'), t('research.subject'), t('research.rule'),
                                    t('research.evidence')])
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(0, 110)
        self.table.setColumnWidth(2, 205)
        self.table.setColumnWidth(3, 240)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        split.addWidget(self.table)
        split.addWidget(self.details)
        split.setSizes([250, 125])
        layout.addWidget(split, 1)
        self.level.currentIndexChanged.connect(self.filter)
        self.search.textChanged.connect(self.filter)
        self.table.currentItemChanged.connect(self.describe)

        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.copy = QPushButton(t('research.copy'))
        self.copy.setToolTip(t('research.copyHint'))
        self.action = QPushButton()
        close = QPushButton(t('research.close'))
        for button in (self.copy, self.action, close):
            button.setAutoDefault(False)
            buttons.addWidget(button)
        buttons.insertStretch(1)
        self.copy.clicked.connect(self.copy_json)
        self.action.clicked.connect(self.toggle)
        close.clicked.connect(self.close)

    def toggle(self):
        if self.job is None:
            self.start()
        else:
            self.cancel()

    def start(self):
        # Clearing the filters emits signals synchronously, before a new job exists.
        self.report = None
        self.table.clear()
        self.count.clear()
        self.search_cache.clear()
        self.details.clear()
        self.identity.clear()
        self.search.clear()
        self.level.setCurrentIndex(0)
        self.copy.setEnabled(False)
        self.copy.setText(t('research.copy'))
        self.owner = self.service()
        if self.owner is None:
            return self.finish(t('research.offline'))
        try:
            profile = self.owner.o.profile().name()
            self.identity.setText(profile)
            if not self.owner.research_status({'select': 'summary'})['terminal']:
                return self.finish(t('research.busy'))
            job = self.owner.research_start(dict(mode='compatibility', profile=profile,
                                                 expectedProfile=profile))
        except Exception as exc:
            return self.finish(t('research.failed', reason=str(exc)))
        self.job = job['id']
        self.identity.setText(t('research.identity', profile=profile, job=self.job))
        self.started = monotonic()
        self.action.setText(t('research.cancel'))
        self.status.setText(t('research.running', seconds=0))
        self.progress.show()
        self.timer.start(500)

    def cancel(self):
        if self.job is not None and self.action.isEnabled() and self.owner is self.service():
            try:
                self.owner.research_cancel({'id': self.job})
                self.action.setEnabled(False)
            except ValueError as exc:
                self.finish(t('research.failed', reason=str(exc)))

    def poll(self):
        if self.owner is not self.service():
            return self.finish(t('research.offline'))
        try:
            job = self.owner.research_status({'id': self.job})
            if job['state'] == 'cancelling':
                self.action.setEnabled(False)
                self.status.setText(t('research.cancelling'))
            elif not job['terminal']:
                self.status.setText(t('research.running', seconds=int(monotonic() - self.started)))
            elif job['state'] == 'done':
                self.show_report(job['result'])
            elif job['state'] == 'cancelled':
                self.finish(t('research.cancelled'))
            elif job['state'] == 'timedOut':
                self.finish(t('research.timeout'))
            else:
                self.finish(t('research.failed', reason=job.get('error', job['state'])))
        except Exception as exc:
            self.finish(t('research.failed', reason=str(exc)))

    def finish(self, message):
        self.timer.stop()
        self.job = self.owner = None
        self.status.setText(message)
        self.progress.hide()
        self.action.setText(t('research.again'))
        self.action.setEnabled(True)

    def show_report(self, report):
        row, = report['profiles']
        counts = row['counts']
        self.finish(t('research.summary', coverage=t('research.complete') if report['readComplete']
                      else t('research.incomplete'), active=row['observed']['active'],
                      errors=counts.get('error', 0), gaps=counts.get('gap', 0),
                      risks=counts.get('risk', 0), reviews=counts.get('review', 0)))
        self.report = report
        self.copy.setEnabled(True)
        self.shown = set(range(len(row['findings'])))
        self.table.addTopLevelItems([QTreeWidgetItem([self.levels[item['level']], item['subject'],
                                                     item['rule'], _label(item)]) for item in row['findings']])
        self.filter()

    def filter(self):
        if not self.report:
            return
        rows = self.report['profiles'][0]['findings']
        matches = findingsearch.matching(rows, self.level.currentData(), self.search.text(),
                                         cache=self.search_cache)
        visible = set(matches)
        for index in visible ^ self.shown:
            self.table.topLevelItem(index).setHidden(index not in visible)
        self.shown = visible
        self.count.setText(f'{len(matches)} / {len(rows)}')
        first = self.table.topLevelItem(matches[0]) if matches else None
        self.table.setCurrentItem(first)
        if first is not None:
            self.table.scrollToItem(first)
        if first is None:
            issues = self.report['projectionIssues']
            self.details.setPlainText(json.dumps(issues, indent=2, ensure_ascii=False) if issues
                                      else t('research.empty'))

    def describe(self, item):
        if item is not None:
            finding = self.report['profiles'][0]['findings'][self.table.indexOfTopLevelItem(item)]
            advice = self.report['recommendations'][finding['rule']]
            self.details.setPlainText(advice + '\n\n' + json.dumps(finding, indent=2, ensure_ascii=False))

    def copy_json(self):
        QApplication.clipboard().setText(json.dumps(self.report, ensure_ascii=False, separators=(',', ':')))
        self.copy.setText(t('research.copied'))
