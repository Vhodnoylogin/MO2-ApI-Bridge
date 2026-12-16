# -*- coding: utf-8 -*-
"""Wire domain services to HTTP paths. Transport and retry execution live in runtime."""

import os
from operator import attrgetter

from . import (base, busy, config, install, installationaudit, launch, loadorder, mods,
               modalui, profiles, reading, updates)
from .base import DANGER_KEY, DANGER_VALUE, one as _one  # noqa: F401


class Endpoint:
    """Bind one route directly to a domain method for the service lifetime."""

    def __init__(self, path, target, *, post=False, fresh=False):
        self.path = path
        self.resolve = attrgetter(target)
        self.post = post
        self.fresh = fresh

    def __get__(self, service, owner):
        return self if service is None else self.resolve(service)


class Services(object):
    def __init__(self, organizer, run_main, docs_path, note=None, cfg=None, launches=None,
                 order_refresh=None, mutations=None, retired=None):
        # note - where to record launches; without it the plugin works silently.
        # cfg - settings; without them the built-in defaults are used and no file read.
        ctx = base.Context(organizer, run_main, docs_path,
                           note or (lambda _msg: None), cfg or config.Config(),
                           mutations=mutations, retired=retired)
        self.ctx = ctx
        self.o = organizer
        self.run_main = run_main
        self.docs = docs_path
        self.note = ctx.note
        self.cfg = ctx.cfg
        self.guard = busy.BusyGuard(ctx, launches)
        self.reader = reading.Reader(ctx, self.guard)
        self.installer = install.Installer(ctx, self.guard)
        self.install_audit = installationaudit.InstallAudit(ctx, self.guard, self.installer,
                                                          self.reader)
        self.profileops = profiles.ProfileOps(ctx, self.guard)
        self.loadorder = loadorder.LoadOrder(ctx, self.guard, order_refresh)
        self.modops = mods.ModOps(ctx, self.guard, self.loadorder.order_refresh,
                                 self.loadorder.preservation_snapshot)
        self.launcher = launch.Launcher(ctx, self.guard)
        self.updater = updates.Updates(ctx, self.guard)

    # ================================================== is MO2 busy
    def on_about_to_run(self, path, *rest):
        return self.guard.on_about_to_run(path, *rest)

    def on_finished_run(self, path, exit_code=0):
        return self.guard.on_finished_run(path, exit_code)

    def prime(self):
        return self.guard.prime()

    def _busy(self):
        return self.guard.busy()

    def _blocked_while_busy(self, op_key):
        return self.guard.refusal(op_key)

    def _window_locked(self):
        return self.guard.window_locked()

    # Compatibility snapshots/seeding for existing offline callers. Production launch
    # bookkeeping is changed only through the host-lifetime LaunchState owner.
    launched = property(lambda s: s.guard.launched,
                        lambda s, v: setattr(s.guard, 'launched', v))
    game_exe = property(lambda s: s.guard.game_exe,
                        lambda s, v: setattr(s.guard, 'game_exe', v))
    _self_hwnd = property(lambda s: s.guard._self_hwnd,
                          lambda s, v: setattr(s.guard, '_self_hwnd', v))
    _starting = property(lambda s: s.guard._starting,
                         lambda s, v: setattr(s.guard, '_starting', v))
    procs = property(lambda s: s.launcher.procs,
                     lambda s, v: setattr(s.launcher, 'procs', v))
    seq = property(lambda s: s.launcher.seq,
                   lambda s, v: setattr(s.launcher, 'seq', v))

    # ================================================== reads
    def _session(self, q=None):
        from . import BUILD_SHA256, __version__
        return {'serverBootId': self.ctx.boot_id, 'instanceId': self.ctx.instance_id,
                'mo2Pid': os.getpid(), 'bridgeVersion': __version__,
                'bridgeBuildSha256': BUILD_SHA256,
                'profilesPath': self.ctx.profiles_root,
                'protocolVersion': 1,
                'capabilities': {
                    'pendingRetryImmediate': True, 'mutationExclusion': 'bridge-host-lifetime',
                    'drainingRestart': True, 'retiredOperationReadback': True,
                    'selectedInstallPreview': True, 'currentInstallVerification': True,
                    'selectedSourcesUnderFomod': True,
                    'qtModalInspection': True,
                    'launchOperationEvidence': True,
                    'vfsBatchVerification': True,
                    'modPathAnalysis': True,
                    'expectedTargets': ['expectedServerBootId', 'expectedInstance', 'expectedProfile'],
                    'snapshotAtomic': False, 'externalWritersTracked': False},
                'mutation': self.ctx.mutations.snapshot()}

    def _operation_status(self, q):
        identifier = _one(q, 'id', '')
        if _one(q, 'jobId', ''):
            if self.ctx.runner is None:
                raise ValueError(base.i18n.t('err.noOperation', id=_one(q, 'jobId', '')))
            return self.ctx.runner.status(_one(q, 'jobId', ''))
        result = self.ctx.retired.status(identifier)
        if result is None:
            result = self.ctx.operations.status(identifier)
        if result['route'] == '/run':
            evidence = self.launcher.operation_launch(result['id'])
            if evidence is not None:
                result['launch'] = evidence
        return result

    def _write_plugins_txt(self, wanted):
        return self.loadorder.write_plugins_txt(wanted)

    def _windows_modals(self, q=None):
        return self.run_main(modalui.inspect_modals)

    def routes(self):
        """Validate the declarations once before starting the HTTP server."""
        get, post, fresh = {}, {}, set()
        for endpoint in vars(Services).values():
            if not isinstance(endpoint, Endpoint):
                continue
            path = endpoint.path
            if path in get or path in post:
                raise ValueError(f'Duplicate endpoint {path}')
            table = post if endpoint.post else get
            table[path] = endpoint.resolve(self)
            if endpoint.fresh:
                fresh.add(path)
        return get, post, frozenset(fresh)

    ping = Endpoint('/ping', 'reader.ping')
    session = Endpoint('/session', '_session')
    operation_status = Endpoint('/operations', '_operation_status')
    api = Endpoint('/api', 'reader.api')
    mods = Endpoint('/mods', 'reader.mods')
    mod = Endpoint('/mod', 'reader.mod')
    analyze = Endpoint('/analyze', 'reader.analyze')
    profiles = Endpoint('/profiles', 'reader.profiles')
    profiles_capabilities = Endpoint('/profiles/capabilities', 'profileops.capabilities')
    plugins = Endpoint('/plugins', 'reader.plugins')
    vfs = Endpoint('/vfs', 'reader.vfs')
    origins = Endpoint('/origins', 'reader.origins')
    resolve = Endpoint('/resolve', 'reader.resolve')
    dirs = Endpoint('/dirs', 'reader.dirs')
    procs_list = Endpoint('/procs', 'launcher.procs_list')
    windows = Endpoint('/windows', 'launcher.windows')
    windows_modals = Endpoint('/windows/modals', '_windows_modals')
    updates = Endpoint('/updates', 'updater.updates')

    refresh = Endpoint('/refresh', 'modops.refresh', post=True)
    install = Endpoint('/install', 'installer.install', post=True)
    install_preview = Endpoint('/install/preview', 'install_audit.preview', post=True)
    install_verify = Endpoint('/install/verify', 'install_audit.verify', post=True)
    toggle = Endpoint('/toggle', 'modops.toggle', post=True)
    plugins_state = Endpoint('/plugins/state', 'loadorder.plugins_state', post=True)
    plugins_order = Endpoint('/plugins/order', 'loadorder.plugins_order', post=True)
    vfsexport = Endpoint('/vfsexport', 'reader.vfsexport', post=True)
    run = Endpoint('/run', 'launcher.run', post=True)
    window = Endpoint('/window', 'launcher.window', post=True)
    mods_priority = Endpoint('/mods/priority', 'modops.mods_priority', post=True)
    mods_rename = Endpoint('/mods/rename', 'modops.mods_rename', post=True)
    profiles_rename = Endpoint('/profiles/rename', 'profileops.rename', post=True)
    profiles_clone = Endpoint('/profiles/clone', 'profileops.clone', post=True)
    profiles_select = Endpoint('/profiles/select', 'profileops.select', post=True)
    profiles_local = Endpoint('/profiles/local', 'profileops.local_flags', post=True)
    mods_remove = Endpoint('/mods/remove', 'modops.mods_remove', post=True)

    vfs_verify = Endpoint('/vfs/verify', 'reader.vfs_verify', post=True, fresh=True)
    analyze_paths = Endpoint('/analyze/paths', 'reader.analyze_paths', post=True, fresh=True)
