"""Modeless view of a single compatibility job in the running Bridge."""
import json
from time import monotonic

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QHBoxLayout, QHeaderView,
                             QLabel, QLineEdit, QPlainTextEdit, QProgressBar, QPushButton,
                             QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import findingsearch
from .i18n import t


def _label(row):
    """Distinguish repeated subjects without changing the underlying report."""
    if row.get('modelIndices'):
        return t('research.modelCount', count=len(row['modelIndices']))
    examples = row.get('examples')
    sample = examples[0] if isinstance(examples, list) and examples else None
    if isinstance(sample, dict):
        sample = sample.get('form') or sample.get('path') or sample.get('name')
    detail = row.get('scriptClass') or row.get('provider') or row.get('path')
    return ' · '.join(x for x in (sample, detail) if isinstance(x, str) and x)


def _source(provider):
    if not provider:
        return t('research.noSource')
    parts = [provider['source']]
    if provider.get('archive'):
        parts.append(provider['archive'])
    if provider.get('crc32') is not None:
        parts.append(f"CRC32 {provider['crc32']:08X}")
    return ' · '.join(value for value in parts if value)


def _model_details(model, partial):
    reasons = {'overridden': t('research.overridden'), 'disabled': t('research.disabled'),
               'overriddenArchive': t('research.overriddenArchive'),
               'unlisted': t('research.unlisted'), 'underLoose': t('research.underLoose'),
               'earlierArchive': t('research.earlierArchive'), 'unmounted': t('research.unmounted')}
    lines = [model['path'], t('research.modelInput', source=_source(model['inputProvider'])),
             t('research.modelWinner', source=_source(model['winnerProvider'])),
             t('research.modelMatches', crc=f"{model['expectedOriginal']:08X}")]
    for item in model['originalMatches']:
        lines.append('  • ' + reasons.get(item['relation'], item['relation']) + ' · ' + _source(item))
    if not model['originalMatches']:
        lines.append(t('research.noMatch'))
    if partial:
        lines.append(t('research.partialMatches'))
    lines.append(t('research.modelHint'))
    return '\n'.join(lines)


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
        panel = QWidget()
        lower = QVBoxLayout(panel)
        lower.setContentsMargins(0, 0, 0, 0)
        self.models = QComboBox()
        self.models.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.models.setAccessibleName(t('research.modelSelect'))
        self.models.setToolTip(t('research.modelSelect'))
        self.models.hide()
        self.models.currentIndexChanged.connect(self.describe_model)
        lower.addWidget(self.models)
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        lower.addWidget(self.details)
        split.addWidget(self.table)
        split.addWidget(panel)
        split.setSizes([230, 175])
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
        self.models.clear()
        self.models.hide()
        self.model_rows = []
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
        profile = self.report['profiles'][0]
        rows = profile['findings']
        matches = findingsearch.matching(rows, self.level.currentData(), self.search.text(),
                                         cache=self.search_cache, profile=profile)
        visible = set(matches)
        for index in visible ^ self.shown:
            self.table.topLevelItem(index).setHidden(index not in visible)
        self.shown = visible
        self.count.setText(f'{len(matches)} / {len(rows)}')
        first = self.table.topLevelItem(matches[0]) if matches else None
        if self.table.currentItem() is first:
            self.describe(first)
        else:
            self.table.setCurrentItem(first)
        if first is not None:
            self.table.scrollToItem(first)
        if first is None:
            issues = self.report['projectionIssues']
            self.details.setPlainText(json.dumps(issues, indent=2, ensure_ascii=False) if issues
                                      else t('research.empty'))

    def describe(self, item):
        self.models.clear()
        self.models.hide()
        self.model_rows = []
        if item is not None:
            profile = self.report['profiles'][0]
            finding = profile['findings'][self.table.indexOfTopLevelItem(item)]
            models = findingsearch.models(finding, profile)
            if models:
                # A query can match the group itself or a subset of its model paths.
                selected = findingsearch.matching(models, query=self.search.text()) or range(len(models))
                self.model_rows = [models[i] for i in selected]
                self.models.addItems([f"{i}/{len(self.model_rows)}   {row['path']}"
                                      for i, row in enumerate(self.model_rows, 1)])
                self.models.show()
                return
            advice = self.report['recommendations'][finding['rule']]
            self.details.setPlainText(advice + '\n\n' + json.dumps(finding, indent=2, ensure_ascii=False))

    def describe_model(self, index):
        if index < 0:
            return
        data = self.report['profiles'][0]['generators']
        row = self.model_rows[index]
        partial = not data['pg'].get('matchesComplete', data['alternativesComplete'])
        self.details.setPlainText(_model_details(row, partial) + '\n\n' +
                                  json.dumps(row, indent=2, ensure_ascii=False))

    def copy_json(self):
        QApplication.clipboard().setText(json.dumps(self.report, ensure_ascii=False, separators=(',', ':')))
        self.copy.setText(t('research.copied'))
