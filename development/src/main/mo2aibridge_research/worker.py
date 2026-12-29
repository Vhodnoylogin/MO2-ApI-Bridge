"""Private Bridge child. One read job on stdin, JSON messages on stdout, no HTTP credentials."""
import json
from pathlib import Path
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mo2aibridge_research import saved_profiles

MAX_FRAME = 16 * 1024 * 1024


def receive():
    line = sys.stdin.buffer.readline(MAX_FRAME + 1)
    if not line.endswith(b'\n') or len(line) > MAX_FRAME:
        raise ValueError('Missing or oversized Bridge message')
    return json.loads(line)


def send(**message):
    line = json.dumps(message, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode() + b'\n'
    if len(line) > MAX_FRAME:
        raise ValueError('Research report exceeds 16 MiB. Select one profile or fewer paths.')
    sys.stdout.buffer.write(line)
    sys.stdout.buffer.flush()


def native_read(port, route, body=None, *, token, timeout):
    """The parent handles only the fixed reads used by observe.sample_using."""
    send(read=route, body=body, port=port, key=token)
    return receive()


def analyze(*, instance, roots, request, previous=None, endpoint=None):
    mode, profile = request['mode'], request.get('profile')
    if previous is None:
        saved = saved_profiles.export(Path(instance), profiles=[profile] if profile else None,
                                      expected_roots=roots)
    else:
        if any(Path(previous['paths'][k]) != Path(v) for k, v in roots.items()):
            raise ValueError('Saved instance changed')
        saved_profiles.recheck(previous)
        saved = previous
        if profile:
            records = [r for r in saved['profiles'] if r['profile'] == profile]
            if not records:
                raise ValueError('Profile is missing from the selected saved report')
            saved = dict(saved, profileFilter=[profile], profiles=records, complete=records[0]['complete'])
    if mode == 'saved':
        return saved
    if mode == 'downloads':
        from mo2aibridge_research.downloads import report
        return report(saved, request.get('archives'))
    if mode == 'project':
        from mo2aibridge_research.profile_layers import summary
        return summary(saved, request.get('paths', []), view=request.get('view', 'physical'))
    if mode == 'generators':
        from mo2aibridge_research.generator_inputs import report
        return report(saved, profile)
    if mode == 'compatibility':
        from mo2aibridge_research.compatibility.check import inspect_saved
        names = [row['profile'] for row in saved['profiles']]
        result = inspect_saved(saved)
        if (result['schema'] != 'skyrim-autotest/compatibility/1' or result['source'] != 'saved'
                or result['liveVerified'] is not False or not isinstance(result['readComplete'], bool)
                or [row['profile'] for row in result['profiles']] != names):
            raise ValueError('Unexpected compatibility report or profile selection')
        return result
    if mode == 'observe':
        from mo2aibridge_research.observe import sample_using
        result = sample_using(saved, profile, native_read, **endpoint,
                              paths=request.get('paths'), pins=request.get('pins'))
        saved_profiles.recheck(saved)
        return result
    raise ValueError('Unknown research mode')


if __name__ == '__main__':
    try:
        if sys.implementation.name != 'cpython' or sys.version_info < (3, 11) or sys.maxsize <= 2**32:
            raise RuntimeError('Research requires CPython 3.11 or newer for Windows x64')
        inputs = receive()
        report = analyze(**inputs)
        if inputs['request']['mode'] == 'compatibility':
            # Frame one profile at a time, followed by its ordered index.
            # The host publishes nothing until the entire job has succeeded.
            for row in report['profiles']:
                send(profile=row)
            report['profiles'] = [row['profile'] for row in report['profiles']]
        send(result=report)
    except Exception as exc:
        send(error=str(exc)[:512] or type(exc).__name__)
        sys.exit(1)
