"""Project real saved orders and INIs on disposable copies without opening MO2.

No source path is sent to the server. The UI, mod directories, executable
entries and VFS remain artificial. This is a profile reader/writer check.
"""
from hashlib import sha256
from pathlib import Path
from secrets import token_hex
import stat
import sys
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import body, contents, running
from compare_resources import STOCK
from compare_screenshots import index

ORDER = ('plugins.txt', 'loadorder.txt', 'modlist.txt')


def sources(root):
    # Reject redirects before reading. Include the exact files TestProfile
    # can consume, except for MO2's per-session save path backup.
    result = {}
    for profile in sorted(root.iterdir()):
        info = profile.lstat()
        if not stat.S_ISDIR(info.st_mode):
            continue
        assert not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        items = {}
        for file in profile.iterdir():
            name = file.name.lower()
            if not name.endswith(('.ini', '.txt')) or name == 'savepath.ini':
                continue
            info = file.lstat()
            assert (not info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT and
                    stat.S_ISREG(info.st_mode) and info.st_size <= 32 << 20)
            assert name not in items
            raw = file.read_bytes()
            assert len(raw) == info.st_size
            items[name] = (info.st_ino, info.st_mtime_ns, raw)
        assert set(ORDER) <= items.keys(), 'Missing source order document'
        result[profile.name] = items
    assert result, 'Expected at least one saved profile'
    return result


def projection(api, first, profiles, seed, documents, runtime, steamvr_modlist=None):
    run = '20261231-200107-' + token_hex(3)
    test = 'Autotest-' + run
    original = contents(profiles/seed)
    pins = {name: sha256(documents[name][2]).hexdigest() for name in ORDER}
    query = urlencode(dict(sourceProfile=seed, expectedProfile='Original',
                           expectedInstance=first['instanceId'], expectedServerBootId=first['serverBootId']))
    assert api('environment?' + query)['sourceOrder']['orderSha256'] == pins
    request = dict(body(first), sourceProfile=seed, testProfile=test, orderSha256=pins,
                   runtime=runtime, screenshots={'mode': 'native'})
    if runtime == 'vr-virtual':
        request['activationHandStartupFixture'] = True
    row = api('environment/prepare', request)
    assert row['ready'], (seed, runtime, row.get('error'))
    evidence = row['evidence']
    assert evidence['profileReady'] and evidence['vfsReady']
    assert evidence['sourceOrder'] == pins
    assert evidence['profile']['screenshots']['initialIndex'] == index(run)
    target = profiles/test
    assert not list((target/'saves').iterdir())
    wands = evidence['profile'].get('activationHandStartupFixture')
    if runtime == 'vr-virtual':
        assert wands['sourceVerified'] and wands['preferencesVerified']
        assert [item['name'] for item in wands['files']] == ['skyrim.ini', 'skyrimprefs.ini']
        for item in wands['files']:
            name = item['name']
            assert item['sourcePresent'] == (name in documents)
            assert item['sourceSha256'] == sha256(documents[name][2] if name in documents else b'').hexdigest()
            projected = (target/name).read_bytes()
            assert item['preparedSha256'] == sha256(projected).hexdigest()
            assert projected.lower().count(b'bactivatewithbothwands=1') == 1
    else:
        assert wands is None
    for filename in ORDER:
        original_bytes = documents[filename][2]
        actual = (target/filename).read_bytes()
        if runtime == 'vr-virtual' and filename == 'modlist.txt':
            assert len(actual) == len(original_bytes)
            assert all(a == b or (a == ord('-') and b == ord('+')) for a, b in zip(actual, original_bytes))
            if steamvr_modlist:
                expected = steamvr_modlist(original_bytes.decode('utf-8-sig')).splitlines()
                assert actual.decode('utf-8-sig').splitlines() == expected
        else:
            assert actual == original_bytes
    assert api('environment')['ready']
    lease = request['leaseId']
    assert api('test/authorize', dict(body(first, test, lease), callerRunId=run))['ready']
    restored = api('environment/restore', body(first, test, lease))
    assert restored['ready'] and restored['evidence']['profileRestored']
    assert not restored['evidence']['profile']['screenshots']['protectionActive']
    assert contents(profiles/seed) == original and not target.exists()


def main(exe, edition, root, stock=None, client=None):
    assert edition in ('se', 'vr')
    steamvr_modlist = None
    if client:
        assert edition == 'vr' and stock
        sys.path.insert(0, str(client))
        from skyrim_autotest.steamvr_profile import steamvr_modlist
    runtime = 'se' if edition == 'se' else 'vr-hardware'
    snapshot = sources(root)
    total = 0
    with running(exe, edition) as (api, _, _, first, profiles):
        assert not profiles.is_relative_to(root) and not root.is_relative_to(profiles)
        runtimes = [runtime]
        if stock is not None:
            raw = stock.read_bytes()
            assert edition == 'vr' and sha256(raw).hexdigest() == STOCK
            (profiles.parent/'game/openvr_api.dll').write_bytes(raw)
            runtimes.append('vr-virtual')
        for number, items in enumerate(snapshot.values()):
            seed = f'Проверка + {number:03}'
            (profiles/seed).mkdir()
            for filename, (_, _, raw) in items.items():
                with (profiles/seed/filename).open('xb') as output:
                    output.write(raw)
            for mode in runtimes:
                projection(api, first, profiles, seed, items, mode, steamvr_modlist)
                total += 1
    assert snapshot == sources(root), 'Saved inputs changed, discard comparison'
    print(edition, len(snapshot), 'profiles,', sum(map(len, snapshot.values())),
          'documents unchanged,', total, 'prepare, recheck, authorize-only and restore cycles')


if __name__ == '__main__':
    main(Path(sys.argv[1]).resolve(strict=True), sys.argv[2], Path(sys.argv[3]).resolve(strict=True),
         Path(sys.argv[4]).resolve(strict=True) if len(sys.argv) > 4 else None,
         Path(sys.argv[5]).resolve(strict=True) if len(sys.argv) > 5 else None)
