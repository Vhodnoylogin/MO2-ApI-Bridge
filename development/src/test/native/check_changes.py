"""Changes only on a disposable, dedicated native-test-* organizer."""
from pathlib import Path
from time import sleep, monotonic
from secrets import token_hex
from urllib.parse import urlencode


def idle(request, profile, timeout=25):
    deadline = monotonic() + timeout
    stable = 0
    while monotonic() < deadline:
        session = request('session?include=ping')
        ping = session['ping']
        if (session['mutation'] is None and ping['profile'] == profile and ping['ok'] and ping['busyKnown']
                and ping['busy'] is None and request('windows/modals').get('dialogs') == []):
            stable += 1
            if stable == 2:
                return
        else:
            stable = 0
        sleep(.12)
    raise AssertionError((profile, ping['profile'], ping['busy']))


def profiles(base, pid, request, first, profile):
    root = base / 'profiles'
    assert base.name in ('native-test-se', 'native-test-vr') and first['mo2Pid'] == pid
    assert Path(first['profilesPath']) == root and profile == 'Bridge Native'
    assert all(not any(saves.iterdir()) for saves in root.glob('*/saves'))
    assert first['capabilities']['profiles'] == request('profiles/capabilities')
    target = dict(expectedServerBootId=first['serverBootId'], expectedProfile=profile,
                  expectedInstance=first['instanceId'])
    refuse = request('profiles/clone', dict(target, profile=profile, newName='NoCopy'))
    assert not refuse['applied'] and refuse['reason'] == 'danger' and not (root/'NoCopy').exists()
    opts = dict(target, iUnderstandTheRisk='yes-I-read-the-docs-and-accept-irreversible-changes')
    active = request('profiles/rename', dict(opts, profile=profile, newName='NoRename'))
    assert not active['applied'] and active['reason'] == 'activeProfile'
    for extra in (dict(newName='..'), dict(newName='bad/name'), dict(newName='Bridge Native'),
                  dict(expectedProfile='other'), dict(localSaves='false')):
        request('profiles/clone', dict(dict(opts, profile=profile, newName='NoCopy'), **extra), 400)
    assert request('profiles/select', dict(opts, profile=profile))['reason'] == 'unchanged'
    source, dest = 'Bridge Copy', 'Bridge Копия'
    assert not (root/source).exists() and not (root/dest).exists()
    create = dict(opts, profile=profile, newName=source, localSaves=True, localSettings=True, operationId=token_hex(12))
    before = request('events')['profileCursor']
    try:
        created = request('profiles/clone', create)
        assert created['applied'] and created['created'] and (root/source).is_dir(), created
        assert created['op'] == 'profileClone' and created['current'] == profile
        assert created['operation']['terminal'] and created['operation']['id'] == request(
            'profiles/clone', create)['operation']['id']
        request('profiles/clone', dict(create, newName='BadRepeat'), 400)
        assert not (root/'BadRepeat').exists()
        copied = request('profile?' + urlencode({'name': source}))
        assert not copied['current'] and copied['localSaves'] and copied['localSettings'], copied
        idle(request, profile)
        rename = request('profiles/rename', dict(opts, profile=source, newName=dest, operationId=token_hex(12)))
        assert rename['applied'] and (root/dest).is_dir() and not (root/source).exists(), rename
        assert rename['undo']['body'] == dict(profile=dest, newName=source)
        idle(request, profile)
        changed = request('profiles/select', dict(opts, profile=dest))
        assert changed['applied'] and changed['before'] == profile and changed['current'] == dest, changed
        idle(request, dest)
        request('profiles/select', dict(opts, profile=profile), 400)
        assert request('ping')['profile'] == dest
        assert request('events')['profileCursor'] > before
    finally:
        actual = request('ping')['profile']
        if actual in (source, dest):
            idle(request, actual)
            restored = request('profiles/select', dict(opts, profile=profile, expectedProfile=actual))
            assert restored['applied'] and restored['current'] == profile
    idle(request, profile)
    assert request('ping')['profile'] == profile and request('session')['mutation'] is None
    print('Native profile clone, flags, rename, UTF-8 selection, retry, refusals and restoration OK', flush=True)
