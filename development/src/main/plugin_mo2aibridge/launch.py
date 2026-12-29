# -*- coding: utf-8 -*-
"""Launching programs inside the VFS, and driving their windows.

Launching is the bridge's most dangerous operation: a foreign process is raised under MO2
with the virtual Data mounted. It sits behind the busy lock like every other change, and
behind the irreversible key as well. The window work exists for WinAPI tools (the DynDOLOD
and TexGen dialogs): closing them through the bridge is what releases the busy state.
"""
import os
import math
import threading
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass, field

from . import config, i18n, operations, programs, winapi
from .base import Domain, flag, one, path_key, safe


SKSE_LOADERS = {
    'skyrim.exe': 'skse_loader.exe',
    'skyrimse.exe': 'skse64_loader.exe',
    'skyrimvr.exe': 'sksevr_loader.exe',
}


@dataclass
class LaunchEvidence:
    operation_record_id: str
    operation_id: str
    caller_run_id: str
    game_exe: str
    loader_exe: str
    executable_paths: dict
    discovery_until: float
    children: dict = field(default_factory=dict)

    def correlation(self):
        return {'operationRecordId': self.operation_record_id,
                'operationId': self.operation_id, 'callerRunId': self.caller_run_id}

    def verified_role(self, path):
        name = os.path.basename(path).casefold()
        if name not in (self.game_exe, self.loader_exe):
            return None
        if self.loader_exe:
            # Edition alone does not identify Skyrim. A same-named binary in an
            # unrelated directory can be a real descendant of the launch.
            expected = self.executable_paths.get(name)
            if not expected or path_key(path) != expected:
                return None
        return 'loader' if name == self.loader_exe else 'game'


def process_card(handle, identity):
    """Capture exit evidence by the same owned handle used to identify the process."""
    running = winapi.process_running(handle)
    code = safe(lambda: winapi.wait_process(handle, 0)) if running is False else None
    if not identity:
        return None, running, code
    current = winapi.process_identity(handle, identity['path']) if running is False else None
    if winapi.same_process(identity, current) and current['exitTime']:
        identity = dict(identity, exitTime=current['exitTime'])
    return dict(identity, alive=running, exit=code), running, code


def game_outcome(root, children):
    games = ([root] if root and root.get('role') == 'game' else []) + children
    running = (True if any(game['alive'] is True for game in games) else
               False if games and all(game['alive'] is False for game in games) else None)
    code = games[0]['exit'] if len(games) == 1 else None
    state = 'observed' if code is not None else 'running' if running is True else 'unknown'
    return {'gameAlive': running, 'gameExit': code, 'gameExitStatus': state}


class Launcher(Domain):

    def __init__(self, ctx, guard):
        super().__init__(ctx, guard)
        # What the bridge launched this session: key -> (handle, pid, name)
        self.procs = {}
        self._edited_programs = None
        self.seq = 0
        self.lock = threading.RLock()
        self.identities, self.evidence, self.operation_keys = {}, {}, {}
        self.owned_handles = set()
        self.closed = False
        self._handle_users = 0
        self._observer = None
        self._stop_observer = threading.Event()
        self.discovery_sec = self._observation_setting('launchDiscoverySec', float, 300)
        self.discovery_poll_sec = self._observation_setting('launchDiscoveryPollMs', float, 5000) / 1000
        self.observed_limit = self._observation_setting('launchObservedProcessesLimit', int, 128)

    def _observation_setting(self, key, convert, maximum):
        value = safe(lambda: convert(self.cfg.get(key)))
        return value if value and 0 < value <= maximum else config.DEFAULTS[key]

    def close(self):
        with self.lock:
            self.closed = True
            self._stop_observer.set()
            handles = self._retire_handles()
        for handle in handles:
            winapi.close_process_handle(handle)

    def _retire_handles(self):
        """Called locked; never close a handle still passed to a native wait/read."""
        if not self.closed or self._handle_users:
            return set()
        handles, self.owned_handles = self.owned_handles, set()
        return handles

    @contextmanager
    def _using_handles(self):
        with self.lock:
            allowed = not self.closed
            if allowed:
                self._handle_users += 1
        try:
            yield allowed
        finally:
            with self.lock:
                if allowed:
                    self._handle_users -= 1
                handles = self._retire_handles()
            for handle in handles:
                winapi.close_process_handle(handle)

    @staticmethod
    def arguments(body):
        if 'argv' not in body:
            return body.get('args') or []
        values = body['argv']
        if ('args' in body or not isinstance(values, list)
                or any(not isinstance(v, str) or '\x00' in v for v in values)):
            raise ValueError(i18n.t('err.runArgv'))
        # MO2 joins its argument fragments; quote ordinary argv items before that join.
        return [subprocess.list2cmdline([value]) for value in values]

    def _request(self, body):
        """Normalize launch input without starting or inspecting a process."""
        wait = flag(body, 'wait')
        default_timeout = self.timeout('runWait') if wait and not body.get('timeout') else None
        if (not isinstance(body.get('binary'), str) or not body['binary'].strip()
                or chr(0) in body['binary']):
            raise ValueError(i18n.t('err.needBinary'))
        cwd = body.get('cwd', '')
        args = body.get('args', [])
        if (not isinstance(cwd, str) or chr(0) in cwd or not isinstance(args, list)
                or any(not isinstance(a, str) or chr(0) in a for a in args)):
            raise ValueError(i18n.t('err.runArgv'))
        timeout = None
        if wait:
            try:
                timeout = float(body.get('timeout') or default_timeout)
            except (TypeError, ValueError, OverflowError):
                raise ValueError(i18n.t('err.runTimeout')) from None
            # WaitForSingleObject takes DWORD milliseconds; 0xffffffff means infinite.
            if not math.isfinite(timeout) or timeout > ((1 << 32) - 2) / 1000:
                raise ValueError(i18n.t('err.runTimeout'))
            timeout = max(0.0, timeout)
        request = {'binary': body['binary'], 'args': self.arguments(body),
                   'cwd': body.get('cwd') or '', 'wait': wait, 'timeout': timeout}
        if 'argv' in body:
            request['argv'] = list(body['argv'])
        return request

    def _catalog(self):
        catalog = programs.inventory(self.o, self._edited_programs)
        if catalog['settingsAvailable'] and all(r['source'] != 'editor' for r in catalog['programs']):
            self._edited_programs = None
        return catalog

    def edit_program(self, body):
        def apply():
            profile = self.ctx.expected(body)
            action, title, fields = programs.parse_edit(body)
            before = {r['title']: r for r in self._catalog()['programs']}
            target = fields.get('title', title)
            result = programs.edit(self.o, action, title, fields, lambda: self.ctx.expected(body))
            rows = result.pop('rows', None)
            if rows is not None:
                for row in rows:
                    source = title if row['title'] == target else row['title']
                    row['toolbar'] = before.get(source, {}).get('toolbar', False)
                self._edited_programs = rows
                catalog = self._catalog()
                result['menuMatches'] = catalog['menuMatches']
                if not result['menuMatches']:
                    result.update(applied=None, reason='menuMismatch')
                current = next((r for r in catalog['programs'] if r['title'] == target), None)
                if action == 'rename':
                    result['newTitle'] = target
                    if any(r['title'] == title for r in catalog['programs']):
                        result.update(applied=None, reason='readbackMismatch')
                if ((current is None) != (action == 'remove') or
                        any(key in fields and (current or {}).get(key) != fields[key]
                            for key in ('customOverwrite', 'forcedLibrariesEnabled'))):
                    result.update(applied=None, reason='readbackMismatch')
            return dict(result, profile=profile, action=action, title=title)
        return self.change('programs', apply, prepare=lambda: self.danger(body, 'programs'))

    def programs(self, _):
        profile, catalog = self.ctx.observe({}, self._catalog)
        return dict(catalog, profile=profile)

    def preview(self, body):
        request = self._request(body)
        profile, (blocked, catalog) = self.ctx.observe(
            body, lambda: (self.guard.refusal('op.run'), self._catalog()))
        return dict(request, profile=profile, blocked=blocked, started=False,
                    **programs.resolve(request, catalog))

    def run(self, body):
        """Launch through MO2 by registered title or file path."""
        request = None
        def prepare():
            nonlocal request
            request = self._request(body)
            # A launched program can modify the virtual Data outside Bridge.
            stop = self.danger(body, 'run')
            if stop:
                stop.update({'binary': body.get('binary'), 'args': body.get('args') or []})
            return stop

        return self.change('run', lambda: self._run(body, request), on_main=False, prepare=prepare)

    def _run(self, body, request):
        binary, args, cwd = request['binary'], request['args'], request['cwd']
        operation = operations.active()
        game_exe = self.guard.game_binary()
        loader_exe = SKSE_LOADERS.get(game_exe)

        def start():
            # The flag lives inside a single main-thread job: MO2 calls onAboutToRun
            # synchronously from startApplication, and jobs run one at a time.
            self.ctx.expected(body)
            stop = self.busy_refusal('run')
            if stop:
                return stop
            game_directory = (safe(lambda: self.o.managedGame().gameDirectory().absolutePath(), '')
                              if loader_exe else '')
            with self.guard.starting():
                handle = self.o.startApplication(binary, args, cwd)
            # OrganizerProxy::startApplication transfers ownership via
            # stealProcessHandle().release(). The Python wrapper returns its integer
            # unchanged. We never pass it back to MO2's waitForApplication.
            pid = winapi.process_id(handle) if winapi.valid_process_handle(handle) else 0
            if not pid:
                # A stale value may designate an unrelated non-process object.
                return False, None, 0, None, game_directory
            if pid == os.getpid():
                winapi.close_process_handle(handle)
                return False, None, 0, None, game_directory
            identity = safe(lambda: winapi.process_identity(handle))
            with self.lock:
                if self.closed:
                    winapi.close_process_handle(handle)
                    handle = None
                else:
                    self.owned_handles.add(handle)
            return True, handle, pid, identity, game_directory
        launch = self.run_main(start)
        if isinstance(launch, dict):
            return launch
        started, handle, pid, identity, game_directory = launch
        if identity is not None:
            executable = os.path.basename(identity['path']).casefold()
            identity['role'] = ('loader' if executable.startswith('skse') else
                                'game' if executable == game_exe else 'tool')
        expected_images = ({name: path_key(os.path.join(game_directory, name))
                            for name in (game_exe, loader_exe)}
                           if loader_exe and os.path.isabs(game_directory) else {})
        evidence = LaunchEvidence(operation.identifier if operation else None,
                                  operation.caller_operation if operation else body.get('operationId'),
                                  operation.caller_run if operation else body.get('callerRunId'),
                                  game_exe, loader_exe, expected_images,
                                  time.monotonic() + self.discovery_sec)
        with self.lock:
            self.seq += 1
            key = '%s:p%d' % (self.ctx.boot_id, self.seq)
            self.procs[key] = (handle, pid, os.path.basename(str(binary)))
            self.identities[key] = identity
            self.evidence[key] = evidence
            if operation:
                self.operation_keys[operation.identifier] = key
            if handle and identity and evidence.executable_paths and not self.closed:
                self._start_observer()
        # A usable handle confirms the native dispatch. Its absence does not prove
        # that no process started, so keep the original receipt for reconciliation.
        res = {'key': key, 'pid': pid, 'binary': binary, 'args': args, 'started': started,
               'serverBootId': self.ctx.boot_id, 'processHandleOwned': bool(handle)}
        if not started:
            res.update(applied=False, reason='nativeStartUnconfirmed')
        if 'argv' in request:
            res['argv'] = request['argv']
        if request['wait'] and started:
            # We wait ourselves rather than through waitForApplication: that one never
            # releases the GIL and stalls the whole interpreter along with the server - the
            # bridge goes silent entirely.
            with self._using_handles() as allowed:
                if handle and allowed:
                    with operations.mutation().process_wait():
                        res['exit'] = winapi.wait_process(handle, request['timeout'])
                    res['waitedBy'] = 'WaitForSingleObject'
                else:
                    res.update(exit=None, waitedBy='unavailable')
        with self._using_handles() as allowed:
            snapshot = self._launch_snapshot(key, allowed)
        for name in ('operationRecordId', 'operationId', 'callerRunId', 'process',
                     'skseLoaders', 'gameChildren', 'gameAlive', 'gameExit', 'gameExitStatus'):
            res[name] = snapshot[name]
        return res

    def _start_observer(self):
        """Called with the registry lock. A launch remains valid if observation cannot start."""
        if self._observer is None:
            try:
                self._observer = threading.Thread(target=self._observe_startup, daemon=True)
                self._observer.start()
            except RuntimeError:
                self._observer = None

    def _observe_startup(self):
        while True:
            with self.lock:
                now = time.monotonic()
                pending = [key for key, record in self.evidence.items()
                           if record.executable_paths and now < record.discovery_until
                           and self.procs[key][0] and self.identities[key]
                           and len(record.children) < self.observed_limit]
                if self.closed or not pending:
                    self._observer = None
                    return
            with self._using_handles() as allowed:
                if allowed:
                    for key in pending:
                        safe(lambda: self._discover(key))
            self._stop_observer.wait(self.discovery_poll_sec)

    def _discover(self, key):
        with self.lock:
            if self.closed:
                return
            handle = self.procs[key][0]
            root = self.identities[key]
            record = self.evidence[key]
            parents = [(handle, root)] + list(record.children.values())
            remaining = self.observed_limit - len(record.children)
        if (not handle or not root or not record.game_exe
                or (record.loader_exe and not record.executable_paths)):
            return
        names = {record.game_exe, record.loader_exe} - {None}
        roles = {}

        def include(path):
            role = record.verified_role(path)
            if role:
                roles[path] = role
            return role is not None

        children = winapi.open_process_descendants(parents, names, remaining, include)
        for child_handle, child in children:
            child['role'] = roles[child['path']]
            identity = (child['pid'], child['creationTime'])
            with self.lock:
                if (not self.closed and identity not in record.children
                        and len(record.children) < self.observed_limit):
                    record.children[identity] = (child_handle, child)
                    self.owned_handles.add(child_handle)
                    continue
            winapi.close_process_handle(child_handle)

    def _launch_snapshot(self, key, allowed, discover=False):
        with self.lock:
            handle, pid, what = self.procs[key]
            identity = self.identities.get(key)
            record = self.evidence.get(key)
        root, alive, code = process_card(handle if allowed else None, identity)
        if record is None:
            # Legacy direct seeding of Services.procs has no operation correlation.
            record = LaunchEvidence(None, None, None, '', None, {}, 0)
            if allowed and root and not handle:
                alive = winapi.identity_alive(identity)
        # Preserve query-time discovery for still-running tools after the startup
        # window, and for games that do not have an SKSE startup watcher.
        if (allowed and discover and record.game_exe and alive is True
                and (not record.loader_exe or time.monotonic() >= record.discovery_until
                     or self._observer is None)):
            self._discover(key)
        with self.lock:
            known = list(record.children.values())
        descendants = [process_card(h if allowed else None, child)[0] for h, child in known]
        games = [child for child in descendants if child['role'] == 'game']
        loaders = [child for child in descendants if child['role'] == 'loader']
        root_role = record.verified_role(root['path']) if root else None
        if root_role:
            root['evidence'] = 'startApplicationHandle'
        if root_role == 'loader':
            loaders.insert(0, root)
        return dict(record.correlation(), key=key, pid=pid, what=what, alive=alive is True,
                    exit=code, process=root, gameChildren=games, skseLoaders=loaders,
                    **game_outcome(root if root_role == 'game' else None, games))

    def operation_launch(self, identifier):
        with self.lock:
            key = self.operation_keys.get(identifier)
        if key is not None:
            with self._using_handles() as allowed:
                return self._launch_snapshot(key, allowed, discover=True)
        return None

    def procs_list(self, _=None):
        """Recheck liveness even for tools whose completion MO2 never reported."""
        with self._using_handles() as allowed:
            with self.lock:
                keys = list(self.procs)
            out = [self._launch_snapshot(key, allowed, discover=True) for key in keys]
            return dict(procs=out, running=sum(x['alive'] for x in out),
                        launchedByMO2=sorted(self.guard.launches.snapshot()),
                        busy=self.guard.busy(), serverBootId=self.ctx.boot_id)

    def windows(self, q):
        pid = int(one(q, 'pid', '0') or 0)
        identity = None
        if not pid:
            key = one(q, 'key', '')
            with self.lock:
                pid = self.procs.get(key, (0, 0, ''))[1]
                identity = self.identities.get(key)
            if pid and (identity is None or not winapi.identity_alive(identity)):
                return {'pid': pid, 'windows': [], 'alive': False, 'key': key,
                        'reason': 'processIdentity'}
        if not pid:
            raise ValueError(i18n.t('err.needPidOrKey'))
        windows = winapi.windows_of(pid)
        if identity is not None and not winapi.identity_alive(identity):
            return {'pid': pid, 'windows': [], 'alive': False, 'key': key,
                    'reason': 'processIdentity'}
        return {'pid': pid, 'windows': windows}

    def window(self, body):
        hwnd = int(body.get('hwnd') or 0)
        action = body.get('action')
        if not hwnd or not winapi.is_window(hwnd):
            raise ValueError(i18n.t('err.noSuchWindow'))
        key = body.get('key')
        verify = None
        if key is not None:
            with self.lock:
                identity = self.identities.get(key) if isinstance(key, str) else None
            def verify(target=hwnd):
                if (not identity or not winapi.identity_alive(identity)
                        or winapi.window_pid(hwnd) != identity['pid']
                        or (target != hwnd and winapi.window_pid(target) != identity['pid'])):
                    raise ValueError(i18n.t('err.processIdentity'))
            verify()
        title = winapi.window_text(hwnd)
        if action == 'close':
            if winapi.window_pid(hwnd) == os.getpid():
                def primary():
                    window = self.ctx.downloads.main
                    return window is None or int(window.effectiveWinId() or 0) == hwnd
                if self.run_main(primary, timeout=2):
                    raise ValueError('Use guarded target=mo2 to close the MO2 main window')
            winapi.close(hwnd, before_post=verify)
            return {'hwnd': hwnd, 'title': title, 'did': 'close'}
        if action == 'click':
            caption = body.get('button') or ''
            if not caption.strip():
                raise ValueError(i18n.t('err.needButton'))
            hit = winapi.click_by_caption(hwnd, caption, before_post=verify)
            if hit is None:
                raise ValueError(i18n.t('err.noButton', button=caption))
            return {'hwnd': hwnd, 'title': title, 'did': 'click', 'button': hit}
        raise ValueError(i18n.t('err.action'))
