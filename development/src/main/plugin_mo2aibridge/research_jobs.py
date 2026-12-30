"""Manage the optional read-only Research worker without importing its Python runtime into MO2."""
from collections import deque
from functools import cached_property
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
import subprocess
import threading
from urllib.parse import parse_qs
import uuid

from .jsonio import compact
from . import __version__, base, config, findingsearch, i18n, programs, research_python, vfsverify

ROOT = Path(__file__).resolve().with_name('research')
REQUIRES_PYTHON = 'CPython >=3.11 x64'
WORKER = 'mo2aibridge_research/worker.py'
ESSENTIAL = {WORKER, 'mo2aibridge_research/saved_profiles.py',
             'mo2_readers/__init__.py', 'mo2_readers/bridge_vfs.py', 'mo2_readers/mo2_profile.py',
             'mo2_readers/pex_format.py', 'mo2aibridge_research/compatibility/__init__.py',
             'mo2aibridge_research/compatibility/check.py', 'mo2aibridge_research/downloads.py'}
PROTOCOL = 2
MAX_FRAME = 16 * 1024 * 1024
MAX_COMPATIBILITY = 64 * 1024 * 1024
TIMEOUT = 120
COMPATIBILITY_TIMEOUT = 1800
MODES = {'saved': set(), 'project': {'paths', 'view', 'savedId'},
         'observe': {'paths', 'pins', 'savedId'}, 'generators': {'savedId'}, 'compatibility': {'savedId'},
         'downloads': {'archives', 'savedId'}}
MAX_ARCHIVES = 256
TARGET = {'expectedInstance', 'expectedProfile', 'expectedServerBootId'}


def _manifest():
    """Discover only the extension in this plugin. Never import code for discovery."""
    try:
        if not ROOT.exists():
            return None, 'notInstalled'
        if ROOT.resolve() != ROOT.absolute():
            return None, 'redirected'
        path = ROOT / 'manifest.json'
        if path.resolve() != path.absolute() or path.stat().st_size > 65536:
            return None, 'invalidManifest'
        data = path.read_bytes()
        info = json.loads(data)
        if (info['extension'], info['version'], info['protocolVersion'], info['target']) != (
                'research', __version__, PROTOCOL, 'windows-x64'):
            return None, 'incompatible'
        hashes = info['sha256']
        if not isinstance(hashes, dict) or not ESSENTIAL <= hashes.keys():
            return None, 'invalidManifest'
        if info.get('requiresPython') != REQUIRES_PYTHON or 'python' in info:
            return None, 'incompatible'
        if not all((ROOT / key).is_file() for key in ESSENTIAL):
            return None, 'incomplete'
        return dict(hashes=hashes, digest=sha256(data).hexdigest()), None
    except (OSError, ValueError, TypeError, KeyError, RuntimeError):
        return None, 'invalidManifest'


def _verify(hashes):
    # A local consistency check, not a signature. Trust the downloaded release as a whole.
    for key, digest in hashes.items():
        if not all(map(base.valid_component, key.split('/'))):
            raise ValueError('Invalid Research package path')
        file = ROOT / key
        if file.resolve() != file.absolute() or base.file_sha256(file) != digest:
            raise ValueError('Research package is incomplete or changed. Reinstall the matching archive.')


def _validate(body):
    mode = body.get('mode')
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError('Expected mode ' + ', '.join(MODES))
    if body.keys() - TARGET - {'mode', 'profile'} - MODES[mode]:
        raise ValueError('Unexpected Research field')
    if 'profile' in body:
        base.folder_name(body['profile'])
    if 'archives' in body:
        names = body['archives']
        if (not isinstance(names, list) or not 1 <= len(names) <= MAX_ARCHIVES
                or not all(base.valid_component(n) and Path(n).suffix.lower() in ('.zip', '.7z', '.rar')
                           for n in names) or len(set(map(str.casefold, names))) != len(names)):
            raise ValueError('Expected 1 to 256 distinct ZIP, 7z or RAR filenames from Downloads')
    if 'view' in body and body['view'] not in ('physical', 'vfs'):
        raise ValueError('Expected view physical or vfs')
    if 'pins' in body and 'paths' in body:
        raise ValueError('Select paths or pins')
    if 'pins' in body:
        pins = body['pins']
        if not isinstance(pins, list) or not all(isinstance(item, dict) for item in pins):
            raise ValueError('Expected an array of pins')
        vfsverify.requested_paths({'paths': [item.get('path') for item in pins]}, config.VFS_VERIFY_MAX_PATHS)
    if 'paths' in body:
        paths = vfsverify.requested_paths(body, config.VFS_VERIFY_MAX_PATHS)
        if mode == 'project':
            prefixes = ('Data/',) if body.get('view') == 'vfs' else ('Data/', 'Root/')
            if not all(path.startswith(prefixes) for path in paths):
                raise ValueError('Use Data/... for VFS or Data/... and Root/... for physical projection')
    return mode


def _send(stream, message):
    data = compact(message, allow_nan=False) + b'\n'
    if len(data) > MAX_FRAME:
        raise ValueError('Research message exceeds 16 MiB. Narrow the query.')
    stream.write(data)
    stream.flush()


def _select(job, args):
    """Read a JSON value from an immutable report. Selectors never reach the filesystem."""
    pointer = args.get('select', '')
    result = value = job.pop('result')
    filtering = args.keys() & {'level', 'q'}
    group = None
    if filtering:
        if job['mode'] == 'compatibility':
            group = re.fullmatch(r'/profiles/([0-9]+)/findings', pointer)
        prefix = {'compatibility': r'/profiles/[0-9]+/generators', 'generators': ''}.get(job['mode'])
        if not group and ('level' in filtering or prefix is None or
                          not re.fullmatch(prefix + r'/pg/manifests/[0-9]+/differences', pointer)):
            raise ValueError('Filter compatibility findings or search ParallaxGen differences with q')
    if pointer == 'summary' and not args.keys() & {'offset', 'limit'}:
        job['summary'] = dict(schema=value['schema'], fields=list(value),
                              counts={k: len(v) for k, v in value.items() if isinstance(v, list)})
        if job['mode'] == 'compatibility':
            job['summary'].update(readComplete=value['readComplete'], profiles=[
                dict(profile=row['profile'], counts=row['counts']) for row in value['profiles']])
        return
    if not pointer.startswith('/'):
        raise ValueError('Expected select=summary or a JSON Pointer into the result')
    for key in pointer[1:].split('/'):
        if '~' in key.replace('~0', '').replace('~1', ''):
            raise ValueError('Invalid JSON Pointer escape')
        key = key.replace('~1', '/').replace('~0', '~')
        if isinstance(value, dict) and key in value:
            value = value[key]
        elif (isinstance(value, list) and key.isascii() and key.isdecimal()
              and str(int(key)) == key and int(key) < len(value)):
            value = value[int(key)]
        else:
            raise ValueError('Unknown Research result field')
    if filtering or args.keys() & {'offset', 'limit'}:
        offset, limit = int(args.get('offset', 0)), int(args.get('limit', 100))
        if offset < 0 or limit < 1 or not isinstance(value, list):
            raise ValueError('Paging requires an array, offset >= 0 and limit >= 1')
        if filtering:
            profile = result['profiles'][int(group[1])] if group else None
            matches = findingsearch.matching(value, args.get('level'), args.get('q', ''), profile=profile)
            indexes = matches[offset:offset + limit]
            job.update(total=len(matches), offset=offset, unfilteredTotal=len(value), sourceIndices=indexes)
            value = [value[i] for i in indexes]
        else:
            job.update(total=len(value), offset=offset)
            value = value[offset:offset + limit]
    job.update(select=pointer, result=value)


class Research:
    def __init__(self, service):
        self.service = service
        self.port = None
        self.jobs = deque(maxlen=3)
        self.lock = threading.RLock()
        self.process = self.stop_reason = None

    @cached_property
    def _python(self):
        # Resolve once per Bridge session, only when a valid add-on is installed.
        return research_python.find(self.service.cfg.get('researchPython'))

    def _package(self):
        package, reason = _manifest()
        if package and not self._python:
            return package, 'pythonUnavailable'
        return package, reason

    def capabilities(self):
        package, reason = self._package()
        return dict(installed=reason != 'notInstalled', available=reason is None, reason=reason,
                    requiresPython=REQUIRES_PYTHON, pythonVersion=f'3.{self._python[0]}' if not reason else None,
                    version=__version__ if package else None, requiredVersion=__version__,
                    manifestSha256=package['digest'] if package else None, protocolVersion=PROTOCOL, modes=list(MODES),
                    findingFilters=['level', 'q'], pgDifferenceFilters=['q'],
                    maxPaths=config.VFS_VERIFY_MAX_PATHS, maxArchives=MAX_ARCHIVES, timeoutSec=TIMEOUT,
                    compatibilityTimeoutSec=COMPATIBILITY_TIMEOUT, maxCompatibilityBytes=MAX_COMPATIBILITY,
                    history=self.jobs.maxlen, maxMessageBytes=MAX_FRAME)

    def _boundary(self, body):
        svc = self.service
        def native():
            profile, generation = svc.ctx.read_boundary(body)
            roots = dict(instance=programs.data_path() or svc.o.basePath(),
                         profiles=str(Path(svc.o.profile().absolutePath()).parent),
                         mods=svc.o.modsPath(), overwrite=svc.o.overwritePath())
            if not svc.ctx.profiles_root or Path(roots['profiles']) != Path(svc.ctx.profiles_root):
                raise ValueError('MO2 profiles root changed. Restart Bridge.')
            game = base.safe(lambda: svc.o.managedGame().gameDirectory().absolutePath())
            if game:
                roots['game'] = game
            if body.get('mode') == 'downloads':
                roots['downloads'] = svc.o.downloadsPath()
            return profile, generation, roots, svc.events({})['profileCursor']
        return svc.run_main(native)

    def _find(self, identifier):
        for job in self.jobs:
            if identifier == job['id']:
                return job
        raise ValueError('Unknown or expired Research id')

    def running(self):
        with self.lock:
            return bool(self.jobs and not self.jobs[0]['terminal'])

    def start(self, body):
        mode = _validate(body)
        package, reason = self._package()
        if reason == 'pythonUnavailable':
            raise ValueError(reason + ' — ' + i18n.t('research.python'))
        if reason:
            raise ValueError('Research unavailable: ' + reason)
        boundary = self._boundary(body)
        profile, _, roots, _ = boundary
        if mode in ('project', 'generators', 'compatibility') and 'game' not in roots:
            raise ValueError('MO2 game directory unavailable for physical analysis')
        request = {key: value for key, value in body.items() if key not in TARGET}
        if mode in ('observe', 'generators'):
            request.setdefault('profile', profile)
        if mode == 'observe' and request['profile'] != profile:
            raise ValueError('Observation requires the active profile')
        with self.lock:
            if self.service.ctx.stopping:
                raise ValueError('Bridge stopping')
            if self.running() or self.service.ctx.downloads.closing:
                raise ValueError('Research busy. Read /research/status before retrying.')
            previous = None
            if 'savedId' in request:
                saved = self._find(request['savedId'])
                if saved['mode'] != 'saved' or saved['state'] != 'done':
                    raise ValueError('Expected a completed saved job')
                if saved['manifestSha256'] != package['digest']:
                    raise ValueError('Research package changed. Start a new saved job.')
                previous = saved['result']
            inputs = dict(instance=roots['instance'], roots=roots, request=request, previous=previous)
            if mode == 'observe':
                # The shared verifier binds every VFS batch to an endpoint and credential.
                # This capability is private to one pipe and never accepted by HTTP.
                if not self.port:
                    raise ValueError('Research endpoint is not ready')
                inputs['endpoint'] = dict(port=self.port, token=secrets.token_hex(32))
            job = dict(id=uuid.uuid4().hex, mode=mode, profile=request.get('profile'),
                       timeoutSec=COMPATIBILITY_TIMEOUT if mode == 'compatibility' else TIMEOUT,
                       serverBootId=self.service.ctx.boot_id, instanceId=self.service.ctx.instance_id,
                       manifestSha256=package['digest'], activeProfile=profile, state='running', terminal=False)
            self.stop_reason = None
            self.jobs.appendleft(job)
            thread = threading.Thread(target=self._run, name='BridgeResearch', daemon=True,
                                      args=(job, inputs, boundary, package['hashes']))
            try:
                thread.start()
            except RuntimeError:
                self.jobs.popleft()
                raise
            return dict(job)

    def status(self, q):
        if q.keys() - {'id', 'select', 'offset', 'limit', 'level', 'q'} or any(
                isinstance(v, list) and len(v) != 1 for v in q.values()):
            raise ValueError('Unexpected or repeated Research parameter')
        args = base.parameters(q)
        with self.lock:
            if 'id' in q:
                job = dict(self._find(args['id']))
            elif self.jobs:
                job = dict(self.jobs[0])
            else:
                return dict(state='idle', terminal=True)
        if 'result' in job and args.keys() - {'id'}:
            _select(job, args)
        return job

    def _stop(self, job, reason):
        with self.lock:
            if not job['terminal'] and not self.stop_reason:
                self.stop_reason = reason
                job['state'] = 'cancelling'
                if self.process is not None:
                    self.process.kill()

    def cancel(self, body):
        if body.keys() != {'id'}:
            raise ValueError('Expected a Research id')
        with self.lock:
            job = self._find(body['id'])
            self._stop(job, 'cancelled')
            return {k: v for k, v in job.items() if k != 'result'}

    def close(self):
        with self.lock:
            if self.jobs:
                self._stop(self.jobs[0], 'cancelled')

    def _read(self, route, body):
        """Private channel. No token, HTTP forwarding or dynamic route dispatch."""
        svc = self.service
        if body is None:
            name, _, query = route.partition('?')
            read = {'session': svc.session, 'events': svc.events, 'ping': svc.ping, 'snapshot': svc.snapshot}
            if name in read:
                return read[name](parse_qs(query))
        elif route in ('vfs/lookup', 'vfs/verify'):
            return (svc.vfs_lookup if route == 'vfs/lookup' else svc.vfs_verify)(body)
        raise ValueError('Unexpected Research read')

    def _exchange(self, process, inputs):
        _send(process.stdin, inputs)
        compatibility = inputs['request']['mode'] == 'compatibility'
        profiles, size = [], 0
        while True:
            line = process.stdout.readline(MAX_FRAME + 1)
            if len(line) > MAX_FRAME or not line.endswith(b'\n'):
                raise ValueError('Missing or oversized Research reply')
            size += len(line)
            if compatibility and size > MAX_COMPATIBILITY:
                raise ValueError('Compatibility report exceeds 64 MiB. Select one profile.')
            message = json.loads(line)
            if 'error' in message:
                raise ValueError(message['error'])
            if compatibility and message.keys() == {'profile'}:
                profiles.append(message['profile'])
                continue
            if 'result' in message:
                if process.wait(timeout=5):
                    raise ValueError('Research worker failed')
                result = message['result']
                if compatibility:
                    if not profiles or result['profiles'] != [row['profile'] for row in profiles]:
                        raise ValueError('Incomplete or unordered compatibility report')
                    result['profiles'] = profiles
                return result
            scope = inputs.get('endpoint')
            if (self.stop_reason or not scope or message.get('port') != scope['port']
                    or not secrets.compare_digest(message.get('key', ''), scope['token'])):
                raise ValueError('Unexpected Research request')
            _send(process.stdin, self._read(message['read'], message['body']))

    def _run(self, job, inputs, boundary, hashes):
        timer = threading.Timer(job['timeoutSec'], self._stop, (job, 'timedOut'))
        outcome = {}
        try:
            timer.start()
            _verify(hashes)
            interpreter = str(self._python[1])
            if research_python.find(interpreter) != self._python:
                raise ValueError(i18n.t('research.python'))
            with self.lock:
                if self.stop_reason:
                    return
                process = self.process = subprocess.Popen(
                    [interpreter, '-I', '-B', '-S', '-X', 'utf8', str(ROOT / WORKER)],
                    cwd=self._python[1].parent, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            with process:
                try:
                    result = self._exchange(process, inputs)
                finally:
                    if process.poll() is None:
                        process.kill()
            if self.stop_reason:
                return
            if self._boundary({'mode': job['mode']}) != boundary:
                raise ValueError('Profile, roots or Bridge state changed during Research')
            field = 'readComplete' if job['mode'] == 'compatibility' else 'complete'
            outcome = dict(state='done', result=result, complete=result[field])
        except Exception as exc:
            outcome = dict(state='failed', error=str(exc)[:512] or type(exc).__name__)
        finally:
            timer.cancel()
            with self.lock:
                self.process = None
                job.update(dict(state=self.stop_reason) if self.stop_reason else outcome, terminal=True)
