# -*- coding: utf-8 -*-
"""Mod updates: the one place where the setup asks Nexus whether a newer file exists.

The bridge asks Nexus itself - through `IOrganizer.createNexusBridge()`, that is by the same
route and with the same API key MO2 uses. Chats and scripts compare nothing: they get both the
facts and the decision from the bridge, and remembering the result is the index's business.

This file is the transport half: the request through MO2's bridge or straight at the API, the
daily allowance, the mod cards and what lies in downloads\\. **The decision is not here** - it
is `updatepolicy.py`, which imports nothing that can reach the network and can therefore be
checked with a table of made-up pages. The rules for comparing files and dates are written down
at the head of that file.

The verdicts are the same words the build index uses: UPDATE-AVAILABLE, UP-TO-DATE,
CANNOT-MATCH, REUPLOADED, DOWNLOADED-NOT-INSTALLED, NO-NEXUS-ID, ERROR.
"""

from functools import cache
import io
import json
import os
import threading
import time
import urllib.error
import urllib.request
import uuid
import weakref

from . import __version__, i18n, winapi
from .base import Domain, one, resolve_nexus_domain, safe
from .updatepolicy import arc_time, decide, stamp

# Nexus file sections by category number, as the API reports them. The number is transport -
# it is what the reply carries; the rules downstream speak only in the words.
CATEGORY = {1: 'main', 2: 'update', 3: 'optional', 4: 'old', 5: 'miscellaneous',
            6: 'deleted', 7: 'archived'}


def _page_key(game, mod_id, domains):
    """A Nexus page identity, preserving game boundaries and configured aliases."""
    game = (game or '').strip().casefold()
    domain = resolve_nexus_domain(game, domains)
    return (domain or game).casefold(), int(mod_id)


def _download_identity(lines):
    """Read the source identity without depending on metadata field order."""
    fields = {}
    for line in lines:
        key, _, value = line.strip().partition('=')
        if key in ('modID', 'fileID', 'gameName'):
            fields[key] = value
    return (fields.get('gameName', ''), int(fields.get('modID') or 0),
            int(fields.get('fileID') or 0))


def _api_integer(value):
    if type(value) not in (int, str):
        raise ValueError
    return int(value)


def _api_file_records(data):
    """Translate one Nexus files payload without accepting an error document as an empty page."""
    if not isinstance(data, dict) or not isinstance(data.get('files'), list):
        raise ValueError
    records = []
    for entry in data['files']:
        if not isinstance(entry, dict):
            raise ValueError
        name, file_name = entry.get('name'), entry.get('file_name')
        if any(value is not None and not isinstance(value, str) for value in (name, file_name)):
            raise ValueError
        file_id = _api_integer(entry['file_id'])
        if file_id <= 0:
            raise ValueError
        try:
            category = _api_integer(entry.get('category_id'))
        except ValueError:
            category = 0
        uploaded = entry.get('uploaded_timestamp')
        records.append({'name': name or '', 'fileName': file_name or '', 'fileId': file_id,
                        'version': str(entry.get('version') or ''),
                        'category': CATEGORY.get(category, str(category)),
                        'time': _api_integer(0 if uploaded in (None, '') else uploaded)})
    return records


class SweepStop(Exception):
    """The sweep must go no further: the key is bad, the allowance is spent, or the link died.

    A separate kind of error is needed because the failure of ONE mod and the failure of the
    CHANNEL are different things. The first is a row in the answer beside the others; the second
    means the next thousand requests will fail in exactly the same way. The sweep stops, what
    was gathered is returned, and one reason is named for the whole answer.
    """

    def __init__(self, key, **kw):
        super().__init__(i18n.t(key, **kw))
        self.key = key


# ================================================================ the area
class Updates(Domain):

    def __init__(self, ctx, guard):
        super().__init__(ctx, guard)
        self._bridge = None
        self._how = ''
        # How Nexus is being asked: '' - not decided yet, 'bridge' - through MO2's own
        # bridge, 'api' - directly, with MO2's key from the Windows credential store.
        self._mode = ''
        self._api_key = None
        self._quota = {}
        self._quota_budget = None
        self._pending = {}
        self._lock = threading.Lock()
        self._closed = threading.Event()
        self._generation = uuid.uuid4().hex
        self._subscriptions = []
        self._seq = 0
        self._next_request = 0.0
        self._clock = time.monotonic
        self._wait = self._closed.wait
        # Consecutive network failures. A dead link has no response code, and the only way to
        # tell it from a single mishap is by counting: one happens, five in a row means the
        # channel is down.
        self._net_fails = 0

    # ---- MO2's own Nexus bridge -------------------------------------------
    def _require_open(self):
        if self._closed.is_set():
            raise SweepStop('upd.closed')

    def _ensure_bridge(self):
        """Create the Nexus bridge once and subscribe to its replies. Called FROM the main
        thread.

        In MO2 2.5.2 subscribing to filesAvailable from Python is impossible: the signal
        carries QList<ModRepositoryFileInfo*>, a type PyQt does not know, and connect is
        refused. MO2's bridge is then not used at all and Nexus is asked directly - see
        _api_files.
        """
        with self._lock:
            self._require_open()
            if self._bridge is not None:
                return self._bridge
        bridge = self.o.createNexusBridge()
        subscriptions = []
        owner = weakref.ref(self)
        generation = self._generation

        def callback(method):
            def receive(*args):
                target = owner()
                if (target is not None and not target._closed.is_set()
                        and target._generation == generation):
                    getattr(target, method)(*args)
            return receive

        try:
            how = '%s/%s' % (
                _connect(bridge, 'filesAvailable', callback('_on_files'), subscriptions),
                _connect(bridge, 'requestFailed', callback('_on_failed'), subscriptions))
        except Exception:
            self._dispose_bridge(bridge, subscriptions)
            raise
        with self._lock:
            closed = self._closed.is_set()
            if not closed:
                self._how, self._bridge, self._subscriptions = how, bridge, subscriptions
        if closed:
            self._dispose_bridge(bridge, subscriptions)
            raise SweepStop('upd.closed')
        self.note(i18n.t('log.nexusBridge', how=self._how))
        return bridge

    @staticmethod
    def _dispose_bridge(bridge, subscriptions):
        """Only called on Qt, apart from deleteLater's thread-safe fallback in close."""
        for unsubscribe in subscriptions:
            safe(unsubscribe)
        safe(lambda: bridge.deleteLater())

    def close(self):
        """Retire this HTTP lifetime; outstanding native/HTTP requests are not cancelled.

        Call before closing the main-thread runner. Waiters wake immediately, callbacks
        cannot publish, and QObject disconnect/deferred deletion runs on its Qt thread.
        No worker is joined and no native call is made while holding the state lock.
        """
        with self._lock:
            if self._closed.is_set():
                return
            self._closed.set()
            self._generation = uuid.uuid4().hex
            self._retire_pending_locked('closed')
            bridge, subscriptions = self._bridge, self._subscriptions
            self._bridge, self._subscriptions, self._api_key = None, [], None
        if bridge is not None:
            try:
                self.run_main(lambda: self._dispose_bridge(bridge, subscriptions))
            except Exception:
                # A runner already closed cannot dispatch disconnect. Closed weak
                # callbacks remain inert; QObject deletion is deferred to its owner.
                safe(lambda: bridge.deleteLater())

    def _choose_mode(self, timeout):
        """Once per session: is MO2's bridge usable, or do we ask the API directly with
        MO2's key."""
        with self._lock:
            self._require_open()
            if self._mode:
                return self._mode
        try:
            self.run_main(self._ensure_bridge, timeout=timeout)
            mode = 'bridge'
        except Exception as exc:
            self.note(i18n.t('log.nexusDirect', error=exc))
            mode = 'api'
        with self._lock:
            self._require_open()
            # A missing-token callback may already have retired native correlation.
            if not self._mode:
                self._mode = mode
            return self._mode

    # ---- asking the API directly -------------------------------------------
    def _key(self):
        """The Nexus API key - the very one MO2 keeps, from the Windows credential store.

        Read once and living only in this object's memory: the bridge hands it out through no
        route and never writes it to the log.
        """
        with self._lock:
            self._require_open()
            key = self._api_key
        if key is None:
            target = self.cfg.get('updates', {}).get('credentialTarget') or ''
            key = winapi.read_generic_credential(target) or ''
            with self._lock:
                self._require_open()
                self._api_key = key
        return key

    def _http_get(self, url, headers, timeout):
        """A GET with headers; separated out so the checks can substitute their own reply."""
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read().decode('utf-8', 'replace')

    def _absorb_quota(self, hdrs):
        """Include failure responses such as 429. Never replenish reserved quota."""
        low = {str(k).lower(): v for k, v in dict(hdrs or {}).items()}
        with self._lock:
            if self._closed.is_set():
                return
            for field in ('daily-remaining', 'hourly-remaining', 'daily-limit'):
                header = 'x-rl-' + field
                if header in low:
                    self._quota[field] = low[header]
            if 'x-rl-daily-remaining' in low:
                self._quota_budget = self._remaining_quota()
            if 'retry-after' in low:
                self._quota['retry-after'] = low['retry-after']

    def _remaining_quota(self):
        """Internal allowance after reservations; called with _lock held."""
        try:
            observed = int(self._quota.get('daily-remaining'))
        except (ValueError, TypeError):
            return self._quota_budget
        return observed if self._quota_budget is None else min(observed, self._quota_budget)

    def _quota_low(self):
        """Called with _lock held; quota is conservative within this HTTP lifetime."""
        left = self._remaining_quota()
        return (left is not None and
                left <= int(self.cfg.get('updates', {}).get('quotaReserve') or 50))

    def quota_exhausted(self):
        """Reserve enough of MO2's shared allowance for the user's own downloads."""
        with self._lock:
            return self._quota_low()

    def _try_admit_locked(self):
        """Commit dispatch now or return its delay; never wait or call transport here."""
        self._require_open()
        if self._quota_low():
            raise SweepStop('upd.quotaLow', left=self._remaining_quota())
        now = self._clock()
        wait_for = self._next_request - now
        if wait_for > 0:
            return wait_for
        delay = max(0.0, float(self.cfg.get('updates', {}).get('delaySec') or 0))
        self._next_request = now + delay
        left = self._remaining_quota()
        if left is not None:
            self._quota_budget = left - 1
        return 0.0

    def _admit(self):
        """Worker-side dispatch gate. Native Qt callers use its nonblocking check."""
        while True:
            with self._lock:
                wait_for = self._try_admit_locked()
                if wait_for <= 0:
                    return
            self._wait(wait_for)

    def _api_files(self, game, mod_id, timeout):
        domain = self.nexus_domain(game)
        if not domain:
            return None, i18n.t('upd.noDomain', game=game or '?')
        key = self._key()
        if not key:
            raise SweepStop('upd.noApiKey')
        upd = self.cfg.get('updates', {})
        url = '%s/v1/games/%s/mods/%d/files.json' % (
            (upd.get('apiHost') or 'https://api.nexusmods.com').rstrip('/'), domain, int(mod_id))
        headers = {'apikey': key, 'Accept': 'application/json',
                   'Application-Name': 'MO2ApIBridge',
                   'Application-Version': upd.get('appVersion') or __version__}
        # Prepare domain/key/headers before admission, so credential or Qt delays
        # cannot accumulate already-admitted direct requests either.
        self._admit()
        try:
            status, hdrs, body = self._http_get(url, headers, timeout)
        except urllib.error.HTTPError as e:
            self._require_open()
            self._absorb_quota(getattr(e, 'headers', None))
            # A PAGE failing and the CHANNEL failing are different things, and they used to
            # be one. A bad key or a spent allowance applies not to one mod but to all of
            # them: carrying on meant sending fifteen hundred certainly-doomed requests, and
            # on a 429 extending the punishment with every one of them.
            if e.code in (401, 403):
                raise SweepStop('upd.badKey', code=e.code)
            if e.code == 429:
                raise SweepStop('upd.rateLimited',
                                retry=self._quota.get('retry-after') or '?')
            with self._lock:
                self._net_fails = 0
            return None, 'HTTP %d %s' % (e.code, (e.reason or '')[:80])
        except Exception as exc:
            with self._lock:
                self._require_open()
                self._net_fails += 1
                fails = self._net_fails
            stop_at = int(upd.get('netFailsBeforeStop') or 5)
            if fails >= stop_at:
                raise SweepStop('upd.networkDown', fails=fails,
                                error=str(exc)[:120])
            return None, str(exc)[:200]
        with self._lock:
            self._require_open()
            self._net_fails = 0
        self._absorb_quota(hdrs)
        try:
            return _api_file_records(json.loads(body)), ''
        except (KeyError, TypeError, ValueError, RecursionError):
            return None, i18n.t('upd.badFileList')

    def _finish_locked(self, token, state, **result):
        slot = self._pending.pop(token)
        slot.update(result, state=state)
        slot['event'].set()

    def _retire_pending_locked(self, state):
        for token in tuple(self._pending):
            self._finish_locked(token, state)

    def _pending_locked(self, token):
        slot = self._pending.get(token)
        if slot is None or self._clock() < slot['deadline']:
            return slot
        self._finish_locked(token, 'timeout')
        return None

    def _take(self, user_data, game=None, mod_id=None):
        page = self._page_key(game, mod_id) if mod_id is not None else None
        with self._lock:
            if self._closed.is_set():
                return None
            if user_data is None or user_data == '':
                # Tokenless payloads cannot distinguish a current request from a
                # timed-out predecessor, even with just one same-page waiter.
                # Retire native correlation and refetch safely via the direct API;
                # the uncorrelated files/error never satisfy any slot.
                if page is not None and any(s['page'] == page for s in self._pending.values()):
                    self._mode = 'api'
                    self._retire_pending_locked('uncorrelated')
                return None
            token = str(user_data)
            slot = self._pending.get(token)
            if slot is None or (page is not None and slot['page'] != page):
                return None
            return self._pending_locked(token)

    def _complete(self, game, mod_id, user_data, *, files=None, error=None):
        slot = self._take(user_data, game, mod_id)
        if slot is None:
            return
        # Conversion can re-enter Qt. Keep it outside the lock, then verify the slot again.
        result = dict(error=error) if error else dict(files=[_file_record(f) for f in (files or [])])
        token = str(user_data)
        with self._lock:
            if not self._closed.is_set() and self._pending_locked(token) is slot:
                self._finish_locked(token, 'done', **result)

    def _on_files(self, game, mod_id, user_data, files):
        self._complete(game, mod_id, user_data, files=files)

    def _on_failed(self, game, mod_id, *rest):
        # Signatures differ between MO2 builds: (game, modId, fileId, userData, error) or
        # (game, modId, userData, error). The error message is always last.
        error = str(rest[-1]) if rest else ''
        user_data = rest[-2] if len(rest) >= 2 else None
        self._complete(game, mod_id, user_data, error=error or 'request failed')

    def _direct_files(self, game, mod_id, timeout):
        result = self._api_files(game, mod_id, timeout)
        self._require_open()
        return result

    def _fetch(self, game, mod_id, timeout):
        """The page's file list, or an error.

        Through MO2's bridge the reply arrives as a signal on the main thread while the server
        thread waits on an event; directly it is plain HTTP from the server thread. There is a
        pause between requests either way: the Nexus API has a daily allowance.
        """
        if not self.nexus_domain(game):
            return None, i18n.t('upd.noDomain', game=game or '?')
        self._choose_mode(timeout)
        with self._lock:
            self._require_open()
            if self._mode == 'api':
                slot = None
            else:
                slot = {'event': threading.Event(), 'files': None, 'error': '',
                        'page': self._page_key(game, mod_id), 'state': 'pending',
                        'deadline': self._clock() + timeout, 'generation': self._generation,
                        'issued': False}
                self._seq += 1
                token = 'upd%s-%d' % (self._generation, self._seq)
                self._pending[token] = slot
        if slot is None:
            return self._direct_files(game, mod_id, timeout)

        def request():
            bridge = self._ensure_bridge()
            with self._lock:
                if self._closed.is_set() or self._pending_locked(token) is not slot:
                    return
                # Qt may have stalled after the worker queued this job. Commit
                # timing/quota only here, immediately before actual native dispatch.
                wait_for = self._try_admit_locked()
                if wait_for > 0:
                    return wait_for
                slot['issued'] = True
            bridge.requestFiles(game, int(mod_id), token)
            return 0.0

        try:
            while True:
                remaining = slot['deadline'] - self._clock()
                if remaining <= 0:
                    break
                wait_for = self.run_main(request, timeout=remaining)
                with self._lock:
                    if slot['state'] != 'pending' or slot['issued']:
                        break
                # A deferred Qt job returns immediately. Only its HTTP worker
                # waits, then requeues the same token under the same deadline.
                self._wait(min(wait_for or 0, max(0.0, slot['deadline'] - self._clock())))
        except Exception as exc:
            with self._lock:
                if slot['state'] == 'pending':
                    self._finish_locked(token, 'failed', error=str(exc))
            if isinstance(exc, SweepStop):
                raise
        slot['event'].wait(max(0.0, slot['deadline'] - self._clock()))
        with self._lock:
            if slot['state'] == 'pending':
                self._finish_locked(token, 'timeout')
            state = slot['state']
        if self._closed.is_set() or state == 'closed':
            raise SweepStop('upd.closed')
        if state == 'uncorrelated':
            return self._direct_files(game, mod_id, timeout)
        if state == 'timeout':
            return None, i18n.t('upd.timeout', sec=timeout)
        return slot['files'], slot['error']

    # ---- local facts -------------------------------------------------------
    def _page_key(self, game, mod_id):
        return _page_key(game, mod_id, self.cfg.get('nexusDomains') or {})

    def _downloads_meta(self):
        """What we downloaded, from the .meta files beside the archives.
        (Nexus game, modID) -> {fileID: archive name}."""
        root, managed_game = self.run_main(lambda: (
            safe(self.o.downloadsPath, '') or '',
            safe(lambda: self.o.managedGame().gameShortName(), '') or ''))
        got = {}
        try:
            names = os.listdir(root)
        except Exception:
            return got, root
        for name in names:
            if not name.lower().endswith('.meta'):
                continue
            archive = name[:-5]
            if not os.path.isfile(os.path.join(root, archive)):
                continue
            try:
                with io.open(os.path.join(root, name), encoding='utf-8', errors='replace') as fh:
                    game, mod_id, file_id = _download_identity(fh)
            except Exception:
                continue
            if mod_id:
                # Older sidecars omit gameName and belong to the managed game.
                page = self._page_key(game or managed_game, mod_id)
                got.setdefault(page, {})[file_id] = archive
        return got, root

    def _installed_time(self, arc, root):
        if not arc:
            return None
        t = arc_time(arc)
        if t:
            return t
        try:
            return int(os.path.getmtime(os.path.join(root, arc)))
        except OSError:
            return None

    def _targets(self, names, want_all, offset, limit):
        """The mod cards to check. Called ON the main thread."""
        ml = self.o.modList()
        managed_game = safe(lambda: self.o.managedGame().gameShortName(), '') or ''
        # Page neighbours matter even for a single requested mod. Keep the native
        # read to one pass and retain only requested cards, in caller order.
        everyone = dict.fromkeys(ml.allModsByProfilePriority(), True)
        requested = set() if want_all else set(names)
        for name in requested:
            everyone.setdefault(name, False)  # A case alias may resolve, but is no extra page neighbour.
        pages, rows, total = {}, {}, 0
        for n, listed in everyone.items():
            m = ml.getMod(n)
            if m is None:
                if want_all or n in requested:
                    rows[n] = {'mod': n, 'missing': True}
                continue
            # Real MO2 also returns -1 for local mods. Keep the native value
            # in the row, but never use it as a Nexus page or contact Nexus.
            nid = safe(lambda: _api_integer(m.nexusId()), 0)
            arc = safe(m.installationFile, '') or ''
            game = (safe(m.gameName, '') or managed_game) if nid > 0 and arc else None
            if game is not None and listed:
                pages.setdefault(self._page_key(game, nid), []).append(arc)
            if want_all:
                if safe(m.isSeparator, False):
                    continue
                total += 1
                if total <= offset or len(rows) >= limit:
                    continue
            elif n not in requested:
                continue
            rows[n] = {'mod': n, 'nexusId': nid,
                       'game': game if game is not None else safe(m.gameName, '') or managed_game,
                       'installationFile': arc,
                       'version': safe(lambda: m.version().displayString(), ''),
                       'mo2NewestVersion': safe(lambda: m.newestVersion().displayString(), ''),
                       'ignoredVersion': safe(lambda: m.ignoredVersion().displayString(), '')}
        out = list(rows.values()) if want_all else [rows[n] for n in names]
        if not want_all:
            total = sum('missing' not in row for row in out)
        return out, total, pages

    # ---- the route ---------------------------------------------------------
    def updates(self, q):
        """GET /updates?mod=A&mod=B  or  /updates?all=1&offset=0&limit=50

        A check against a live Nexus through MO2. Works while MO2 is busy: it is a read.
        """
        names = (q or {}).get('mod') or []
        if isinstance(names, str):
            names = [names]
        want_all = one(q, 'all', '') not in ('', '0', 'false', 'no')
        if not names and not want_all:
            raise ValueError(i18n.t('err.needModOrAll'))
        upd = self.cfg.get('updates', {})
        limit = int(one(q, 'limit', str(upd.get('maxPerCall') or 50)))
        offset = int(one(q, 'offset', '0') or 0)
        timeout = float(one(q, 'timeout', str(upd.get('timeoutSec') or 30)))
        started = self._clock()

        targets, total, pages = self.run_main(
            lambda: self._targets(names, want_all, offset, limit))
        got_all, dl_root = (self._downloads_meta() if any(t.get('nexusId', 0) > 0 for t in targets)
                            else ({}, ''))
        rows, stopped = [], ''
        file_cache = {}
        # One disk observation per archive for this sweep, even across page neighbours.
        installed_time = cache(self._installed_time)
        for t in targets:
            if self.quota_exhausted():
                with self._lock:
                    left = self._remaining_quota()
                stopped = i18n.t('upd.quotaLow', left=left)
                break
            try:
                rows.append(self._check_one(t, got_all, dl_root, timeout, pages, file_cache, installed_time))
            except SweepStop as exc:
                stopped = str(exc)
                # Retain the failing target even if it was the only one requested.
                rows.append(dict(t, checked=False, verdict='ERROR', why=stopped, error=stopped))
                self.note(i18n.t('log.sweepStopped', why=stopped))
                break
        with self._lock:
            quota, mode = dict(self._quota), self._mode
        res = {'count': len(rows), 'mods': rows, 'elapsedSec': round(self._clock() - started, 1),
               'checked': sum(1 for r in rows if r.get('checked')),
               'rule': 'files-and-dates, version labels are not ordered',
               # The sweep may have stopped short of the list: then it says why, and how
               # many mods went unasked. A silently truncated answer would read as
               # "everything was checked", and that would be untrue.
               'stopped': stopped, 'unchecked': max(0, len(targets) - len(rows)),
               # How Nexus was asked, and how many API requests remain in the allowance
               'via': mode or 'none', 'quota': quota}
        if want_all:
            res.update(offset=offset, limit=limit, total=total,
                       more=offset + len(rows) < total)
        return res

    def _check_one(self, t, got_all, dl_root, timeout, pages=None, file_cache=None, installed_time=None):
        installed_time = installed_time or self._installed_time
        if t.get('missing'):
            return dict(t, checked=False, verdict='ERROR', why=i18n.t('err.noSuchMod', mod=t['mod']))
        if t['nexusId'] <= 0:
            return dict(t, checked=False, verdict='NO-NEXUS-ID', why=i18n.t('upd.noNexusId'))
        if file_cache is None:
            file_cache = {}
        page = self._page_key(t['game'], t['nexusId'])
        if page in file_cache:
            files, error = file_cache[page], ''
        else:
            files, error = self._fetch(t['game'], t['nexusId'], timeout)
            if files is not None:
                file_cache[page] = files
        if files is None:
            return dict(t, checked=False, verdict='ERROR', why=i18n.t('upd.failed', error=error), error=error)
        # Keep accepting the older unscoped snapshots supplied to this helper;
        # route snapshots above always use the qualified page identity.
        got = got_all.get(page, got_all.get(t['nexusId'], {}))
        got_names = set(got.values())
        inst_time = installed_time(t['installationFile'], dl_root)
        inst_id = next((fid for fid, arc in got.items() if arc == t['installationFile']), 0)
        # The install moment is taken per page: the latest among the archives all of its mods
        # were built from. A patch built from an old archive does not mean the page's newest
        # file is not installed - it stands as a neighbouring mod.
        mates = list((pages or {}).get(page, (pages or {}).get(t['nexusId'], []))) + [t['installationFile']]
        page_time = max([installed_time(a, dl_root) or 0 for a in mates] or [0]) or None
        disk_time = max([page_time or 0] +
                        [installed_time(a, dl_root) or 0 for a in got_names]) or None
        d = decide(files, set(got), got_names, page_time,
                   limit=int(self.cfg.get('updates', {}).get('newerLimit') or 3),
                   disk_time=disk_time)
        return dict(t, checked=True, verdict=d['verdict'],
                   why=i18n.t(d['why'], **d['whyArgs']),
                   installed={'file': t['installationFile'], 'fileId': inst_id,
                              'time': inst_time, 'date': stamp(inst_time),
                              'pageTime': page_time, 'pageDate': stamp(page_time)},
                   downloaded=sorted(got.values()),
                   newest=d['newest'], items=d['items'], extra=d['extra'],
                   files=len(files))


# ================================================================ mobase plumbing
def _connect(bridge, name, callback, subscriptions=None):
    """Subscribe to the bridge's reply by whichever means this MO2 build offers.

    In some builds it is a method onFilesAvailable(callback), in others a Qt signal
    filesAvailable or filesAvailable_ with .connect(). All are tried, in order.
    """
    cap = name[0].upper() + name[1:]
    reg = getattr(bridge, 'on' + cap, None)
    if callable(reg):
        reg(callback)
        return 'on' + cap
    for attr in (name, name + '_'):
        sig = getattr(bridge, attr, None)
        connect = getattr(sig, 'connect', None)
        if callable(connect):
            connect(callback)
            if subscriptions is not None:
                subscriptions.append(lambda: sig.disconnect(callback))
            return attr
    raise RuntimeError('nexus bridge has no %s' % name)


def _secs(value):
    """A QDateTime, a number or a string -> seconds since the epoch, or 0."""
    convert = getattr(value, 'toSecsSinceEpoch', None)
    return int(safe(convert, 0) or 0) if callable(convert) else safe(lambda: int(value), 0)


def _text(value):
    f = getattr(value, 'displayString', None)
    if callable(f):
        return safe(f, '') or ''
    return '' if value is None else str(value)


def _file_record(f):
    """A flat file record out of ModRepositoryFileInfo: only what the decision needs."""
    g = lambda attr, default=None: safe(lambda: getattr(f, attr), default)
    cat = safe(lambda: int(g('fileCategory')), 0)
    return {'name': _text(g('name', '')) or '',
            'fileName': _text(g('fileName', '')) or '',
            'fileId': int(g('fileID', 0) or 0),
            'version': _text(g('version', '')),
            'category': CATEGORY.get(cat, str(cat)),
            'time': _secs(g('fileTime'))}
