# -*- coding: utf-8 -*-
"""Shared ground for the domain classes: context, the change wrapper, the reply shape.

The domain layer is split into classes by area - busy state, reads, installing, the mod
list, plugin order, launching. They all need the same things: `IOrganizer`, a way into the
main thread, somewhere to record what happened, the settings. That is `Context`. `Domain`
is the base of an area class: it holds the context and the busy lock, and it knows one
shared procedure for any change.

The procedure, and it is the same one for all setup-write routes:

    refuse if MO2 is busy  ->  validate the input  ->  do the work  ->  sign the reply

Signing means two keys added to every reply about a change: `op` (which operation) and
`applied` (was it done), plus `reason` (`busy` or `danger`) on any refusal. Existing keys
are left alone: a reply shape may only gain keys, or other callers break silently.
"""
import os
import hashlib
import uuid

from . import i18n, operations

DANGER_KEY = 'iUnderstandTheRisk'
DANGER_VALUE = 'yes-I-read-the-docs-and-accept-irreversible-changes'


def one(q, key, default):
    """One parameter from the query string: parse_qs hands back lists, we want a string."""
    v = (q or {}).get(key)
    return v[0] if isinstance(v, list) and v else (v if isinstance(v, str) else default)


def parameters(q):
    """Single-valued query fields, in the same shape as a JSON request."""
    return {key: one(q, key, None) for key in (q or {})}


def flag(body, key, default=False):
    """A boolean field of the request body, strictly.

    `bool()` will not do here: the string "false" is truthy in Python, so a request of
    {"active": "false"} used to enable a mod and report success - the opposite of what was
    asked. Shell and curl clients send booleans as strings all the time, so strings are
    parsed explicitly and anything unrecognised is a refusal rather than a guess: on a
    switch like withArchive, the price of guessing is a file in the Recycle Bin.
    """
    v = (body or {}).get(key)
    if v is None:
        return default
    if isinstance(v, bool):
        return v
    if isinstance(v, int) and v in (0, 1):
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ('true', 'yes', 'on', '1'):
            return True
        if s in ('false', 'no', 'off', '0'):
            return False
    raise ValueError(i18n.t('err.badFlag', key=key, value=v))


def setting_bool(value):
    if isinstance(value, bool):
        return value
    if type(value) is int and value in (0, 1):
        return bool(value)
    if isinstance(value, str) and value.lower() in ('true', 'false', '1', '0'):
        return value.lower() in ('true', '1')
    return None


_RESERVED_NAMES = frozenset({'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'} | {
    prefix + digit for prefix in ('COM', 'LPT') for digit in '123456789¹²³'})


def valid_component(name):
    """A Windows path component, excluding device names, streams and aliases."""
    return (isinstance(name, str) and bool(name) and not name.endswith((' ', '.'))
            and not any(c in '<>:"/\\|?*' or ord(c) < 32 for c in name)
            and name.partition('.')[0].rstrip(' ').upper() not in _RESERVED_NAMES)


def folder_name(name):
    """Mod folders must match the requested name exactly."""
    if not isinstance(name, str) or not name.strip():
        raise ValueError(i18n.t('err.needName'))
    if not valid_component(name) or name != name.strip():
        raise ValueError(i18n.t('err.badName', name=name))
    return name


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def path_key(path):
    """Canonical path for comparison only. Keep the native spelling for MO2 calls."""
    return os.path.normcase(os.path.realpath(path))


def inside(root, path):
    """Is path inside root.

    The second line of defence after folder_name: the name is checked, but the folder
    itself is created by MO2, and making sure it landed where expected is cheaper than
    taking it on trust.
    """
    r = os.path.realpath(root)
    p = os.path.realpath(path)
    return p == r or p.startswith(r + os.sep)


def safe(fn, default=None):
    """The call's value or a default: on some mods the card methods raise."""
    try:
        v = fn()
        return v if v is not None else default
    except Exception:
        return default


def stamp(res, op, applied=True):
    """Sign a reply with its operation. It only adds: existing keys are never touched."""
    if isinstance(res, dict):
        res.setdefault('op', op)
        res.setdefault('applied', applied)
    return res


def resolve_nexus_domain(game, domains, managed_game='', managed_domain='', fallback=''):
    """Resolve explicit configuration or the requested managed game's own section.

    The host's domain describes only its managed game. A different game must
    have an explicit mapping or a configured fallback; matching mod IDs alone
    never establish that the two Nexus pages are the same.
    """
    key = (game or '').strip().casefold()
    override = next((value for name, value in domains.items()
                     if name.casefold() == key and value), '')
    if override:
        return override.strip()
    if not key or key == (managed_game or '').strip().casefold():
        return (managed_domain or fallback or '').strip()
    return (fallback or '').strip()


class NativeOperationError(RuntimeError):
    def __init__(self, code, receipt=None):
        self.code = code
        self.receipt = dict(receipt or {}, failure=code)
        super().__init__(i18n.t(self.message_key, reason=code))


class Context(object):
    """Everything any area needs: MO2, the main thread, the log, the docs, the settings."""

    def __init__(self, organizer, run_main, docs, note, cfg, mutations=None, retired=None):
        self.o = organizer
        self.run_main = run_main
        self.docs = docs
        self.note = note
        self.cfg = cfg
        self.stopping = False
        self.mutations = mutations or operations.MutationOwner()
        self.retired = retired or operations.RetiredOperations()
        self.runner = getattr(run_main, '__self__', None)
        self.boot_id = getattr(self.runner, 'boot_id', None) or uuid.uuid4().hex
        profile_path = safe(lambda: organizer.profile().absolutePath(), '')
        self.profiles_root = os.path.dirname(os.path.abspath(profile_path)) if profile_path else ''
        self.instance_id = hashlib.sha256(path_key(self.profiles_root).encode('utf-8')).hexdigest()
        capacity = self.retired.remaining(cfg.get('operationLimit'))
        self.operations = operations.Operations(self.boot_id, capacity,
                                                cfg.get('operationWaitSec'),
                                                cfg.get('operationStageLimit'), note)

    def on_qt_thread(self):
        thread = getattr(self.runner, 'thread', None)
        if not callable(thread):
            return False
        from PyQt6.QtCore import QThread
        return QThread.currentThread() == thread()

    def expected(self, body):
        """Check target fields on Qt and return the profile from the same observation."""
        profile = self.o.profile().name()
        for key, actual in (('expectedServerBootId', self.boot_id),
                            ('expectedInstance', self.instance_id),
                            ('expectedProfile', profile)):
            value = body.get(key)
            if value is not None and (not isinstance(value, str) or value != actual):
                raise ValueError(i18n.t('err.expectedMismatch', field=key, actual=actual))
        return profile

    def read_boundary(self, body, *, single_sample=False):
        """A cheap guard for native reads. Only Bridge writes carry a generation."""
        profile = self.expected(body)
        generation = self.mutations.read_generation(sampling_boot=self.boot_id if single_sample else None)
        return profile, generation

    def observe(self, body, read):
        """Detach native values in one Qt job, detecting overlapping Bridge changes."""
        def sample():
            before = self.read_boundary(body, single_sample=True)
            result = read()
            if before != self.read_boundary(body, single_sample=True):
                raise ValueError('Profile or Bridge state changed')
            return before[0], result
        return self.run_main(sample)

    def operation(self, identifier):
        previous = self.retired.status(identifier)
        return self.operations.status(identifier) if previous is None else previous


class Domain(object):
    """Base of a domain area. Holds the context and the busy lock."""

    def __init__(self, ctx, guard):
        self.ctx = ctx
        self.o = ctx.o
        self.run_main = ctx.run_main
        self.note = ctx.note
        self.cfg = ctx.cfg
        self.guard = guard
        self._domains = {}

    # ---- the shared change procedure ---------------------------------------
    def busy_refusal(self, op):
        stop = self.guard.refusal('op.' + op)
        return self._refusal(stop, op, 'busy') if stop else None

    def change(self, op, fn, timeout=None, on_main=True, prepare=None):
        """Run a write operation through the shared procedure.

        op       operation name without a prefix: 'toggle', 'install', ... - i18n key 'op.<op>'
        fn       the work itself; by default it runs on MO2's main thread
        timeout  seconds to wait for the main thread; None means the transport default
        on_main  False when the work enters the main thread by itself where needed
                 (installing: unpacking and copying do not need the main thread)
        prepare  input validation on the server thread, before the main one; it may raise
                 ValueError or return a ready refusal (the irreversible lock, for instance)

        Busy is checked FIRST, before the arguments are parsed: a "busy" refusal must come
        back even for an obviously malformed request, or the reply will not reveal that the
        manager is busy at all.
        """
        stop = self.busy_refusal(op)
        if stop:
            return stop
        if prepare is not None:
            stop = prepare()
            if stop:
                return self._refusal(stop, op, 'danger')
        lease = self.ctx.mutations.acquire(op, self.ctx.boot_id)
        if lease is None:
            return self._refusal({'applied': False,
                                  'blocked': i18n.t('op.' + op),
                                  'why': i18n.t('err.mutationBusy'),
                                  'mutation': self.ctx.mutations.snapshot()}, op, 'mutationBusy')
        try:
            if self.ctx.stopping:
                raise RuntimeError(i18n.t('err.runnerClosed'))
            with operations.using_mutation(lease):
                return self._change_owned(op, fn, timeout, on_main)
        finally:
            lease.release()

    def _change_owned(self, op, fn, timeout, on_main):
        if on_main:
            def checked():
                # Admission can precede Qt execution by seconds. A launch or modal may
                # have made the host busy while this job was waiting in the queue.
                return self.busy_refusal(op) or fn()
            res = self.run_main(checked, timeout=timeout) if timeout else self.run_main(checked)
        else:
            res = fn()
        return stamp(res, op)

    def danger(self, body, op):
        """The irreversible lock's refusal, or None when the key was passed correctly."""
        if (body.get(DANGER_KEY) or '') != DANGER_VALUE:
            return self._refusal({'applied': False,
                                  'blocked': i18n.t('op.' + op),
                                  'why': i18n.t('danger.why', key=DANGER_KEY),
                                  'docs': self.ctx.docs}, op, 'danger')
        return None

    @staticmethod
    def _refusal(res, op, reason):
        res.setdefault('reason', reason)
        return stamp(res, op, applied=False)

    # ---- small things several areas need ------------------------------------
    def timeout(self, name):
        return self.cfg.timeout(name)

    def limit(self, name='listLimit'):
        return int(self.cfg.get(name) or 0)

    def nexus_domain(self, game):
        """The Nexus section for a game, or an empty string when it cannot be determined.

        Ask MO2 itself only for its managed game: gameNexusName() describes
        that game, not an arbitrary game named in a mod's metadata. The table
        in settings supplies explicit mappings, including Skyrim VR's SSE section.

        There must be no blind default here. While there was one, a mod of an unknown game
        was looked up in the Skyrim SE section, Nexus honestly returned the page of a
        DIFFERENT mod with the same id, and the bridge passed confident judgement on
        someone else's files. A false answer is worse than a refusal: a refusal at least
        shows that there is no answer.
        """
        key = (game or '').strip().casefold()
        if key in self._domains:
            return self._domains[key]
        domains = self.cfg.get('nexusDomains') or {}
        dom = resolve_nexus_domain(key, domains)
        if not dom:
            def managed_identity():
                managed = self.o.managedGame()
                name = safe(managed.gameShortName, '') or ''
                domain = (safe(managed.gameNexusName, '') or '') if (
                    not key or key == name.strip().casefold()) else ''
                return name, domain
            name, domain = safe(lambda: self.run_main(managed_identity), ('', ''))
            dom = resolve_nexus_domain(key, domains, name, domain,
                                      self.cfg.get('nexusDomainDefault'))
        self._domains[key] = dom
        return dom

    def nexus_url(self, game, nid):
        """A link to the mod page. Built from nexusId: on some mods m.url() returns a bare
        domain with no /mods/<id>, which makes a link to nowhere."""
        if not nid or nid <= 0:
            return ''
        dom = self.nexus_domain(game)
        if not dom:
            return ''
        return 'https://www.nexusmods.com/%s/mods/%d' % (dom, nid)
