"""Live MO2 download barrier. Never infer a transfer from files in shared Downloads."""
from collections import Counter
import os
import stat

from . import downloadchannel as channel, nativeinstall, operations


# In MO2 2.5.2 DownloadList::data has no text for DOWNLOADING (progress
# delegate) or NOFETCH (the final rename). Both must block an automated close.
_STATES = {
    'active': ('Started', 'Pausing', 'Canceling', 'Fetching Info'),
    'pending': ('Pending',),
    'paused': ('Paused',),
    'failed': ('Error', 'Canceled'),
    'finished': ('Downloaded', 'Installed', 'Uninstalled'),
}
QUIET_MS = 1500
STALE_MS = 5000


def _empty_pause(organizer, model, index, birth):
    """Match a paused MO2 row to one empty file that predates this process."""
    # MO2 strips .unfinished from downloadPath(), even when the final archive
    # also exists. COL_FILETIME belongs to the actual output, not the label.
    try:
        path = organizer.downloadManager().downloadPath(index)
        partial = path + '.unfinished'
        if (len(os.path.splitdrive(partial)[0]) != 2
                or not nativeinstall.in_downloads(partial, organizer.downloadsPath())):
            return None
        info = os.stat(partial, follow_symlinks=False)
        created = getattr(info, 'st_birthtime_ns', info.st_ctime_ns)
        stamp = model.index(index, 3).data()
        if (not stat.S_ISREG(info.st_mode) or info.st_size or not info.st_ino or info.st_nlink != 1
                or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
                or max(created, info.st_mtime_ns) >= (birth - 116444736000000000) * 100
                or not stamp.isValid() or stamp.toMSecsSinceEpoch() != created // 1000000):
            return None
        try:
            final = os.stat(path, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if getattr(final, 'st_birthtime_ns', final.st_ctime_ns) // 1000000 == created // 1000000:
                return None
        return os.path.normcase(partial), info.st_dev, info.st_ino, created, info.st_mtime_ns
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError, IndexError):
        return None


def labels(translate):
    result = {None: 'active', '': 'active'}
    for category, texts in _STATES.items():
        for text in texts:
            label = translate('DownloadList', text)
            previous = result.setdefault(label, category)
            if previous != category:
                result[label] = 'unknown'
    return result


class DownloadActivity:
    """Qt owns the observations. HTTP reads an immutable snapshot without waiting."""

    def __init__(self, ctx, events):
        self.ctx = ctx
        self.events = events
        self.publisher = self.timer = self.model = self.window = None
        self.main = None
        self._close_lease = None
        self.current = None
        self.quiet_since = None
        self.resetting = False
        self.rows = []
        self.initial_pauses = None

    def start(self, window):
        from PyQt6.QtCore import QTimer

        self.window = window
        if os.name == 'nt':
            try:
                self.publisher = channel.Publisher()
            except (OSError, ValueError, TypeError):
                self.ctx.note('Launch Queue download notifications unavailable')
        self.timer = QTimer()
        self.timer.timeout.connect(self.refresh)
        self.refresh()
        self.timer.start(1000)

    def _connect(self, model):
        if self.model is model:
            return
        if self.model is not None:
            self._disconnect()
        self.model = model
        model.modelAboutToBeReset.connect(self._reset)
        model.modelReset.connect(self._rescan)
        model.dataChanged.connect(self._changed)
        model.destroyed.connect(self._gone)

    def _disconnect(self):
        previous, self.model = self.model, None
        if previous is not None:
            for name, fn in (('dataChanged', self._changed), ('modelAboutToBeReset', self._reset),
                             ('modelReset', self._rescan), ('destroyed', self._gone)):
                try:
                    getattr(previous, name).disconnect(fn)
                except (RuntimeError, TypeError):
                    pass

    def _gone(self, *_):
        self.model = None
        self._reset()

    def _reset(self):
        self.rows = []
        self.resetting = True
        if not self.ctx.stopping:
            self._observe({'unknown': 1})

    def _rescan(self):
        self.resetting = False
        self.refresh()

    def _classify(self, i):
        return self.states.get(self.model.index(i, 1).data(), 'unknown')

    def _counts(self):
        counts = Counter(self.rows)
        # Only the initial scan can admit entries. Intersect by identity on
        # every transition so a resumed transfer cannot regain the exception.
        previous = self.initial_pauses
        self.initial_pauses = set()
        if self.publisher and counts['paused'] and (previous is None or previous):
            seen = Counter(_empty_pause(self.ctx.o, self.model, i, self.publisher.birth)
                           for i, state in enumerate(self.rows) if state == 'paused')
            self.initial_pauses = {key for key, n in seen.items() if key and n == 1
                                   and (previous is None or key in previous)}
            counts['preexistingPaused'] = len(self.initial_pauses)
            counts['paused'] -= len(self.initial_pauses)
        return counts

    def _changed(self, first, last, *_):
        # A progress update usually has no effect on the barrier.
        if self.resetting or self.ctx.stopping:
            return
        try:
            if not 0 <= first.row() <= last.row() < len(self.rows):
                return self.refresh()
            indexes = range(first.row(), last.row() + 1)
            values = [self._classify(i) for i in indexes]
            if self.rows[indexes.start:indexes.stop] != values:
                self.rows[indexes.start:indexes.stop] = values
                self._observe(self._counts())
        except Exception:
            self._observe({'unknown': 1})

    def refresh(self):
        if self.ctx.stopping:
            return
        try:
            from PyQt6.QtCore import QCoreApplication
            from PyQt6.QtWidgets import QApplication
            window = self.window
            if window is None:
                if not isinstance(QCoreApplication.instance(), QApplication):
                    raise ValueError('No main window')
                window, = [w for w in QApplication.topLevelWidgets()
                           if w.metaObject().className() == 'MainWindow']
            _, model = nativeinstall.download_model(self.ctx.o, window)
            self.main = window
            if model is not self.model:
                self._connect(model)
                self.resetting = False
            if self.resetting:
                return self._observe({'unknown': 1})
            self.states = labels(QCoreApplication.translate)
            self.rows = [self._classify(i) for i in range(model.rowCount())]
            counts = self._counts()
        except Exception:
            self.rows = []
            self.main = None
            counts = {'unknown': 1}
        self._observe(counts)

    def _observe(self, counts):
        now = channel.ticks()
        prev = self.current
        if prev and not 0 <= now - prev['updatedTickMs'] <= STALE_MS:
            self.quiet_since = None
        values = {name: counts.get(name, 0)
                  for name in ('active', 'pending', 'paused', 'preexistingPaused', 'failed', 'unknown')}
        if values['active'] or values['pending']:
            state = 'busy'
        elif values['unknown']:
            state = 'unknown'
        elif values['failed']:
            state = 'failed'
        elif values['paused']:
            state = 'paused'
        else:
            if self.quiet_since is None:
                self.quiet_since = now
            state = 'idle' if now - self.quiet_since >= QUIET_MS else 'settling'
        if state not in ('idle', 'settling'):
            self.quiet_since = None
        values.update(state=state, closeBlocked=state != 'idle')
        if state == 'unknown' and self.resetting and self.model is not None:
            values['reason'] = 'model-reset'
        changed = (not prev or prev.get('reason') != values.get('reason')
                   or any(prev.get(key) != value for key, value in values.items()))
        seq = (prev['seq'] if prev else 0) + int(changed)
        self.current = dict(values, schema=channel.SCHEMA, pid=os.getpid(),
                            birth=self.publisher.birth if self.publisher else None,
                            serverBootId=self.ctx.boot_id, instanceId=self.ctx.instance_id,
                            seq=seq, updatedTickMs=now)
        if self.publisher:
            try:
                self.publisher.send(self.current, changed)
            except (OSError, ValueError):
                self.publisher.close()
                self.publisher = None
        if changed:
            self.events.add('downloads.' + state, download=self.current)

    def snapshot(self):
        row = self.current
        if row and not self.ctx.stopping and 0 <= channel.ticks() - row['updatedTickMs'] <= STALE_MS:
            return dict(row)
        return dict(schema=channel.SCHEMA, state='unknown', closeBlocked=True,
                    reason='stale' if row else 'unavailable')

    @property
    def closing(self):
        return self._close_lease is not None

    def _release_close(self):
        if self.closing:
            lease, self._close_lease = self._close_lease, None
            lease.release()

    def request_close(self, service, body):
        """One explicit, guarded main-window close. Notifications never call this."""
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication
        from .base import DANGER_KEY, DANGER_VALUE

        if (body.get('action') != 'close' or body.get(DANGER_KEY) != DANGER_VALUE
                or 'hwnd' in body or 'key' in body
                or not all(body.get(k) for k in ('expectedServerBootId', 'expectedInstance', 'expectedProfile'))
                or any(type(body.get(k)) is not int for k in
                       ('expectedPid', 'expectedBirth', 'expectedDownloadSeq', 'expectedTickMs'))):
            raise ValueError('Explicit MO2 close requires acknowledgement, session and download identity')

        # Capture the tracked HTTP operation before crossing to the Qt thread.
        # Only this exact record can attest that close() was never called.
        record = operations.active()

        def permitted(phase):
            if self.ctx.stopping:
                raise ValueError('Bridge stopping')
            self.ctx.expected(body)
            if not service.guard.game_exe or service.guard.busy(refresh_game=False):
                raise ValueError('MO2 busy or game unknown')
            if service.research.running() or QApplication.activeModalWidget() is not None:
                raise ValueError('Research or modal window active')
            # The caller's idle observation is only a hint. Re-read even if Qt has
            # not delivered dataChanged yet, including rows filtered from the UI.
            self.refresh()
            row = self.snapshot()
            if (not self.main or not self.main.isEnabled() or not row.get('birth')
                    or (row['pid'], row['birth']) != (body['expectedPid'], body['expectedBirth'])
                    or not 0 <= channel.ticks() - body['expectedTickMs'] <= STALE_MS):
                raise ValueError('MO2 download state changed, busy or unavailable')
            if (record is not None and record.caller_operation and record.route == '/window'
                    and record.caller_operation == body.get('operationId')
                    and 0 < body['expectedDownloadSeq'] < row['seq']
                    and (row['state'] in ('busy', 'settling', 'idle') or row.get('reason') == 'model-reset')):
                record.defer_mo2_close(body['expectedDownloadSeq'], row, phase)
                return False
            if row['closeBlocked'] or row['seq'] != body['expectedDownloadSeq']:
                raise ValueError('MO2 download state changed, busy or unavailable')
            return True

        def schedule():
            if self.closing:
                raise ValueError('MO2 close already pending')
            generation = self.ctx.mutations.read_generation()
            result = dict(target='mo2', requested=permitted('beforeSchedule'), shutdownObserved=False,
                          pid=os.getpid(), downloadSeq=body['expectedDownloadSeq'])
            if not result['requested']:
                return dict(result, applied=False, reason='downloadsChanged')

            def finish():
                if self._close_lease is not lease:
                    return  # stopped, or this callback was already consumed
                try:
                    if permitted('beforeQtClose') and self._close_lease is lease:
                        self.main.close()
                except Exception:
                    self.ctx.note('MO2 close cancelled after final state check')
                finally:
                    self._release_close()

            # Keep the same exclusion as /profiles/select after HTTP acknowledges
            # the request. Research admission checks closing under this same lock.
            with service.research.lock:
                if self.ctx.stopping or service.research.running():
                    raise ValueError('Research active or Bridge stopping')
                lease = self.ctx.mutations.acquire(operations.MO2_CLOSE, self.ctx.boot_id,
                                                   expected_generation=generation)
                if lease is None:
                    raise ValueError('Bridge mutation changed during close')
                self._close_lease = lease
            try:
                QTimer.singleShot(150, finish)
            except Exception:
                self._release_close()
                raise
            return result

        return self.ctx.run_main(schedule, timeout=2)

    def close(self):
        self._release_close()
        if self.timer:
            self.timer.stop()
            self.timer = None
        self._disconnect()
        if self.publisher:
            self.publisher.close()
            self.publisher = None
        self.current = self.window = self.main = self.quiet_since = None
        self.rows = []
