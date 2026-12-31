# -*- coding: utf-8 -*-
"""Wire domain services to HTTP paths. Transport and retry execution live in runtime."""

import os
from operator import attrgetter
from pathlib import Path

from . import (base, busy, config, downloadactivity, fomod, inspection, install, installationaudit, launch, loadorder, mods,
               modalui, operations, profiles, reading, research_jobs, updates)
from .base import DANGER_KEY, DANGER_VALUE, one as _one  # noqa: F401

API_DOCUMENT = Path(__file__).with_name('API.md')


def _forward(owner, field):
    """Expose a compatibility field without copying state from its owner."""
    return property(attrgetter(f'{owner}.{field}'),
                    lambda service, value: setattr(getattr(service, owner), field, value))


class Endpoint:
    """Bind one route directly to a domain method for the service lifetime."""

    def __init__(self, path, target, *, post=False, fresh=False, research=False):
        self.path = path
        self.resolve = attrgetter(target)
        self.post = post
        self.fresh = fresh
        self.research = research
        if research and post and not fresh:
            raise ValueError('Research reads must bypass the operation store')

    def __get__(self, service, owner):
        return self if service is None else self.resolve(service)


class Services(object):
    def __init__(self, organizer, run_main, docs_path, note=None, cfg=None, launches=None,
                 order_refresh=None, mutations=None, retired=None, events=None):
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
        self.inspect = inspection.Inspection(self.reader)
        self.event_log = events or inspection.Events()
        ctx.downloads = downloadactivity.DownloadActivity(ctx, self.event_log)
        self.installer = install.Installer(ctx, self.guard)
        self.fomod = fomod.Fomod(ctx, self.installer.archives)
        self.install_audit = installationaudit.InstallAudit(ctx, self.guard, self.installer,
                                                          self.reader)
        self.profileops = profiles.ProfileOps(ctx, self.guard)
        self.loadorder = loadorder.LoadOrder(ctx, self.guard, order_refresh)
        self.modops = mods.ModOps(ctx, self.guard, self.loadorder.order_refresh,
                                 self.loadorder.preservation_snapshot)
        self.launcher = launch.Launcher(ctx, self.guard)
        self.updater = updates.Updates(ctx, self.guard)
        self.research = research_jobs.Research(self)

    # Resolve the current domain method on access, as for HTTP endpoints.
    on_about_to_run = property(attrgetter('guard.on_about_to_run'))
    on_finished_run = property(attrgetter('guard.on_finished_run'))
    prime = property(attrgetter('guard.prime'))
    _busy = property(attrgetter('guard.busy'))
    _blocked_while_busy = property(attrgetter('guard.refusal'))
    _window_locked = property(attrgetter('guard.window_locked'))
    _write_plugins_txt = property(attrgetter('loadorder.write_plugins_txt'))

    launched = _forward('guard', 'launched')
    game_exe = _forward('guard', 'game_exe')
    _self_hwnd = _forward('guard', '_self_hwnd')
    _starting = _forward('guard', '_starting')
    procs = _forward('launcher', 'procs')
    seq = _forward('launcher', 'seq')

    # ================================================== reads
    def _session(self, q=None):
        from . import BUILD_SHA256, __version__
        vfs_limit = self.cfg.vfs_path_limit()
        include = _one(q, 'include', '')
        if include not in ('', 'ping'):
            raise ValueError('Supported session include: ping')
        # Default discovery must not queue Qt work on an unresponsive manager.
        ping = self.reader.ping() if include else None
        mutation = self.ctx.mutations.snapshot()
        return {'serverBootId': self.ctx.boot_id, 'instanceId': self.ctx.instance_id,
                'mo2Pid': os.getpid(), 'bridgeVersion': __version__,
                'bridgeBuildSha256': BUILD_SHA256,
                'profilesPath': self.ctx.profiles_root,
                'protocolVersion': 1,
                **({'ping': ping} if include else {}),
                'capabilities': {
                    'pendingRetryImmediate': True, 'mutationExclusion': 'bridge-host-lifetime',
                    'drainingRestart': True, 'retiredOperationReadback': True,
                    'profiles': self.profileops.capabilities(),
                    'modListFields': sorted(self.reader.MOD_FIELDS),
                    'apiHelp': '/help', 'agentHelp': '/help?topic=agents', 'installBackends': ['native'],
                    'downloadActivity': downloadactivity.channel.SCHEMA,
                    'guardedMO2Close': True, 'mo2CloseDeferral': operations.MO2_CLOSE_DEFERRAL,
                    'sessionPing': True,
                    'selectedInstallPreview': True, 'currentInstallVerification': True,
                    'selectedSourcesUnderFomod': True,
                    'qtModalInspection': True,
                    'launchOperationEvidence': True,
                    'vfsBatchVerification': vfs_limit > 0,
                    'vfsBatchPathLimit': vfs_limit,
                    'vfsOriginsOnly': vfs_limit > 0, 'modToggleBatchLimit': self.modops.limit(),
                    'research': self.research.capabilities(),
                    'researchAccess': self.cfg.get('researchAccess') is True,
                    'researchRoutes': sorted(method + ' ' + path for method, path in RESEARCH_ROUTES),
                    'vfsArchiveOriginCoverage': True,
                    'modPathAnalysis': vfs_limit > 0,
                    'expectedTargets': ['expectedServerBootId', 'expectedInstance', 'expectedProfile'],
                    'snapshotAtomic': False, 'externalWritersTracked': False},
                'mutation': mutation,
                'mo2ClosePending': mutation is not None and mutation['op'] == operations.MO2_CLOSE}

    def _mods_preview(self, body):
        return self.modops.preview(body, self.reader)

    def _events(self, q):
        result = self.event_log.read(q, self.ctx)
        result['downloadActivity'] = self.ctx.downloads.snapshot()
        return result

    def _window(self, body):
        if body.get('target') == 'mo2':
            return self.ctx.downloads.request_close(self, body)
        return self.launcher.window(body)

    def _operation_status(self, q):
        identifier = _one(q, 'id', '')
        job = _one(q, 'jobId', '')
        if job:
            if self.ctx.runner is None:
                raise ValueError(base.i18n.t('err.noOperation', id=job))
            return self.ctx.runner.status(job)
        result = self.ctx.operation(identifier)
        if result['route'] == '/run':
            evidence = self.launcher.operation_launch(result['id'])
            if evidence is not None:
                result['launch'] = evidence
        return result

    def _windows_modals(self, q=None):
        return self.run_main(modalui.inspect_modals)

    def _help(self, q):
        from . import __version__
        topic = _one(q, 'topic', 'api')
        if q and (set(q) != {'topic'} or q['topic'] != [topic] or topic not in ('api', 'agents')):
            raise ValueError('Choose one help topic, api or agents')
        source = API_DOCUMENT.with_name('AGENTS.md') if topic == 'agents' else API_DOCUMENT
        return {'version': __version__, 'markdown': source.read_text(encoding='utf-8')}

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

    # Session and discovery
    help = Endpoint('/help', '_help', research=True)
    session = Endpoint('/session', '_session', research=True)
    events = Endpoint('/events', '_events', research=True)
    ping = Endpoint('/ping', 'reader.ping', research=True)
    api = Endpoint('/api', 'reader.api')
    operation_status = Endpoint('/operations', '_operation_status')

    # Optional, read-only Research extension
    research_start = Endpoint('/research/start', 'research.start', post=True, fresh=True, research=True)
    research_status = Endpoint('/research/status', 'research.status', research=True)
    research_cancel = Endpoint('/research/cancel', 'research.cancel', post=True, fresh=True, research=True)

    # Mods and updates
    mods = Endpoint('/mods', 'reader.mods', research=True)
    mod = Endpoint('/mod', 'reader.mod')
    mod_conflicts = Endpoint('/mod/conflicts', 'reader.mod_conflicts')
    mod_files = Endpoint('/mod/files', 'reader.mod_files', research=True)
    analyze = Endpoint('/analyze', 'reader.analyze')
    analyze_paths = Endpoint('/analyze/paths', 'reader.analyze_paths', post=True, fresh=True, research=True)
    updates = Endpoint('/updates', 'updater.updates')
    toggle = Endpoint('/toggle', 'modops.toggle', post=True)
    mods_priority = Endpoint('/mods/priority', 'modops.mods_priority', post=True)
    mods_rename = Endpoint('/mods/rename', 'modops.mods_rename', post=True)
    mods_remove = Endpoint('/mods/remove', 'modops.mods_remove', post=True)
    refresh = Endpoint('/refresh', 'modops.refresh', post=True)

    # Profiles and snapshots
    profiles = Endpoint('/profiles', 'profileops.profiles', research=True)
    profile = Endpoint('/profile', 'profileops.profile')
    profiles_capabilities = Endpoint('/profiles/capabilities', 'profileops.capabilities')
    profiles_clone = Endpoint('/profiles/clone', 'profileops.clone', post=True)
    profiles_select = Endpoint('/profiles/select', 'profileops.select', post=True)
    profiles_rename = Endpoint('/profiles/rename', 'profileops.rename', post=True)
    snapshot = Endpoint('/snapshot', 'inspect.snapshot', research=True)
    snapshot_diff = Endpoint('/snapshot/diff', 'inspect.diff', post=True, fresh=True, research=True)

    # Plugins and dependencies
    plugins = Endpoint('/plugins', 'reader.plugins', research=True)
    mods_preview = Endpoint('/mods/preview', '_mods_preview', post=True, fresh=True)
    dependencies = Endpoint('/dependencies', 'inspect.graph', research=True)
    diagnostics = Endpoint('/diagnostics', 'inspect.diagnostics', research=True)
    plugins_state = Endpoint('/plugins/state', 'loadorder.plugins_state', post=True)
    plugins_order = Endpoint('/plugins/order', 'loadorder.plugins_order', post=True)

    # Virtual Data and Overwrite
    vfs = Endpoint('/vfs', 'reader.vfs', research=True)
    install_target = Endpoint('/install/target', 'install_audit.target')
    origins = Endpoint('/origins', 'reader.origins')
    resolve = Endpoint('/resolve', 'reader.resolve')
    vfs_lookup = Endpoint('/vfs/lookup', 'reader.vfs_lookup', post=True, fresh=True, research=True)
    vfs_verify = Endpoint('/vfs/verify', 'reader.vfs_verify', post=True, fresh=True, research=True)
    dll = Endpoint('/runtime/dll', 'reader.dll', research=True)
    overwrite = Endpoint('/overwrite', 'inspect.overwrite', research=True)
    vfsexport = Endpoint('/vfsexport', 'reader.vfsexport', post=True)

    # FOMOD and installation
    fomod_options = Endpoint('/fomod/options', 'fomod.options')
    fomod_validate = Endpoint('/fomod/validate', 'fomod.validate', post=True, fresh=True)
    fomod_plan = Endpoint('/fomod/plan', 'fomod.plan', post=True, fresh=True)
    install_preview = Endpoint('/install/preview', 'install_audit.preview', post=True)
    install = Endpoint('/install', 'installer.install', post=True)
    install_verify = Endpoint('/install/verify', 'install_audit.verify', post=True)

    # Programs and windows
    programs = Endpoint('/programs', 'launcher.programs')
    edit_program = Endpoint('/programs/edit', 'launcher.edit_program', post=True)
    run_preview = Endpoint('/run/preview', 'launcher.preview', post=True, fresh=True)
    run = Endpoint('/run', 'launcher.run', post=True)
    procs_list = Endpoint('/procs', 'launcher.procs_list')
    windows = Endpoint('/windows', 'launcher.windows')
    windows_modals = Endpoint('/windows/modals', '_windows_modals')
    window = Endpoint('/window', '_window', post=True)


RESEARCH_ROUTES = frozenset(
    ('POST' if endpoint.post else 'GET', endpoint.path)
    for endpoint in vars(Services).values() if isinstance(endpoint, Endpoint) and endpoint.research)
