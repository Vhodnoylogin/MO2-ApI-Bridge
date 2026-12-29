"""Observe native directory and plugin-list refreshes across Bridge sessions."""
import threading

from . import i18n


class RefreshMonitor:
    """One host-lifetime native hook for refresh, removal and order verification.

    Directory callbacks precede the final PluginList::refresh in MO2. Completion
    requires a subsequent onRefreshed event, emitted after native constraints and
    active load-order indexes have actually been recomputed.
    """
    def __init__(self):
        self.lock = threading.RLock()
        self.attached = False
        self.on_refresh = None
        self.waits = []

    def attach(self, plugins, notify=None):
        if not self.attached:
            callback = getattr(plugins, 'onRefreshed', None)
            if callback is None or not callback(self._refreshed):
                raise RuntimeError(i18n.t('err.orderCapability'))
            self.attached = True
        if notify is not None:
            self.on_refresh = notify
        return True

    def cycle(self, domain, prepare, before_refresh, timeout, error='err.orderCapability'):
        """Use the caller's Qt dispatcher for validation and refresh in one job.

        A refusal skips refresh, waiting and the request marker.
        """
        wait = {'event': threading.Event(), 'directory': False, 'complete': False}

        def directory():
            with self.lock:
                if wait in self.waits:
                    wait['directory'] = True

        def begin():
            stop = prepare()
            if stop is not None:
                return stop
            self.attach(domain.o.pluginList())
            with self.lock:
                self.waits.append(wait)
            if not domain.o.onNextRefresh(directory, False):
                raise RuntimeError(i18n.t(error))
            before_refresh()
            domain.o.refresh(True)

        try:
            stop = domain.run_main(begin)
            if stop is not None:
                return stop
            if not wait['event'].wait(timeout):
                return 'timeout'
            return 'observed' if wait['complete'] else 'cancelled'
        finally:
            with self.lock:
                if wait in self.waits:
                    self.waits.remove(wait)

    def _refreshed(self):
        with self.lock:
            for wait in self.waits:
                if wait['directory']:
                    wait['complete'] = True
                    wait['event'].set()
        if self.on_refresh:
            self.on_refresh()

    def cancel(self):
        with self.lock:
            for wait in self.waits:
                wait['event'].set()
            self.waits.clear()
