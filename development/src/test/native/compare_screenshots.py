"""Lock only artificial screenshots in the private native HTTP fixture."""
from hashlib import sha256
import errno
import os
from pathlib import Path
from secrets import token_hex
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_control import body, contents, running, SOURCE
from compare_resources import STOCK
from compare_saves import changed


def locked(path):
    try:
        fd = os.open(path, os.O_WRONLY)
    except PermissionError as exc:
        assert exc.errno in (errno.EACCES, errno.EPERM), exc
    else:
        os.close(fd)
        raise AssertionError('original is writable during the session')
    try:
        path.rename(path.with_suffix('.moved'))
    except PermissionError as exc:
        assert exc.errno in (errno.EACCES, errno.EPERM), exc
    else:
        raise AssertionError('original could be replaced during the session')


def index(run):
    return 100000 + int(sha256(run.encode('ascii')).hexdigest()[:6], 16)


def request(first, runtime):
    target = 'Autotest-20261231-200102-' + token_hex(3)
    return dict(body(first), sourceProfile=SOURCE, testProfile=target, runtime=runtime, screenshots={'mode': 'native'})


def screen(result):
    return result['evidence']['profile']['screenshots']


def exercise(api, first, profiles, runtime):
    assert first['capabilities']['environmentScreenshots'] == 'profile-counter/1'
    root = profiles.parent/'game'
    pictures = root/'Screenshots'
    pictures.mkdir(exist_ok=True)
    old = [root/'ScreenShot1.bmp', pictures/'Game.DDS', root/'world.JPEG', pictures/'image.png', root/'view.jpg']
    for i, path in enumerate(old):
        path.write_bytes(b'test image ' + bytes([i]))
    config = profiles.parent/'runtime/MO2ApIBridge/environment-resources.json'
    config.write_bytes(b'invalid and unrelated')
    donor = profiles/SOURCE/'skyrimprefs.ini'
    donor.write_bytes(b'\xef\xbb\xbf[Display]\r\niScreenShotIndex=17\r\nsScreenShotBaseName=ScreenShot\r\n')
    for invalid in (None, False, {}, {'mode': 'desktop'}, {'mode': 'native', 'outDir': str(root)}):
        bad = dict(request(first, runtime), screenshots=invalid)
        assert not api('environment/prepare', bad)['applied']
    for leaf in ('skyrim.ini', 'skyrimvr.ini', 'skyrimcustom.ini', 'initweaks.ini'):
        invalid = profiles/SOURCE/leaf
        invalid.write_bytes(b'[Display]\nsScreenShotBaseName=../outside\n')
        assert not api('environment/prepare', request(first, runtime))['applied']
        invalid.unlink()
    valid = donor.read_bytes()
    for extra in (b'sScreenShotBaseName=ScreenShot;../unsafe\r\n',
                  b'sScreenShotBaseName=ScreenShot#alternate\r\n',
                  b'ISCREENSHOTINDEX=23\r\n',
                  b'[Display]\riScreenShotIndex=17\r',
                  b'[Display]suffix\nsScreenShotBaseName=ScreenShot\n',
                  b'\x00'):
        donor.write_bytes(valid + extra)
        prior = contents(profiles)
        refused = api('environment/prepare', request(first, runtime))
        assert not refused['applied'] and not refused.get('recoveryRequired'), refused
        assert contents(profiles) == prior
        for path in old:
            os.close(os.open(path, os.O_WRONLY))
    donor.write_bytes(valid)
    trial = request(first, runtime)
    collision = pictures/('sCreEnSHoT00' + str(index(trial['testProfile'][9:])) + '.bmp')
    collision.write_bytes(b'not ours')
    row = api('environment/prepare', trial)
    assert not row['applied'] and 'collides' in row['error'], row
    assert collision.read_bytes() == b'not ours'
    collision.unlink()
    live = request(first, runtime)
    temp, lease = live['testProfile'], live['leaseId']
    run = temp[9:]
    expected = index(run)
    before, files = contents(profiles), contents(root)
    result = api('environment/prepare', live)
    assert result['ready'], result.get('error')
    receipt = dict(mode='native', initialIndex=expected, protectedFiles=len(old), originalsVerified=True,
                   preferencesVerified=True, defaultBaseNameVerified=True, protectionActive=True)
    assert screen(result) == receipt and screen(api('environment')) == receipt
    prefs = profiles/temp/'skyrimprefs.ini'
    text = prefs.read_bytes()
    assert b'iScreenShotIndex=' + str(expected).encode() in text and donor.read_bytes().endswith(b'ScreenShot\r\n')
    for path in old:
        locked(path)
    op = lambda: changed(first, temp, lease, callerRunId=run)
    next_index = text.replace(str(expected).encode(), str(expected + 1).encode())
    prefs.write_bytes(next_index)
    assert not api('test/authorize', op())['ready']
    prefs.write_bytes(text.replace(b'=ScreenShot\r\n', b'=D:/external/Capture\r\n'))
    assert not api('test/authorize', op())['ready']
    prefs.write_bytes(text)
    assert api('test/dispatch', op())['ready']
    # A later game-written counter is accepted, an earlier one is not.
    prefs.write_bytes(next_index)
    assert screen(api('environment')) == receipt
    prefs.write_bytes(text.replace(str(expected).encode(), str(expected - 1).encode()))
    assert not api('test/authorize', op())['ready']
    prefs.write_bytes(next_index)
    assert api('test/dispatch', op())['ready']
    for path in old:
        locked(path)
    late = root/'ScreenShot901.bmp'
    late.write_bytes(b'another owner')
    assert not api('test/authorize', op())['ready']
    assert not api('environment')['ready']
    for path in old:
        locked(path)
    refused = api('environment/restore', body(first, temp, lease), 500)
    assert refused['recoveryRequired'] and not refused['ready'] and late.read_bytes() == b'another owner'
    for path in old:
        locked(path)
    # Only the fixture retires its own late image. Bridge must keep the
    # lease until the game-root inventory has actually returned to normal.
    late.unlink()
    reply = api('environment/restore', body(first, temp, lease))
    assert reply['ready'] and screen(reply) == dict(receipt, protectionActive=False), reply
    assert contents(profiles) == before and contents(root) == files
    for path in old:
        os.close(os.open(path, os.O_WRONLY))
    print(runtime, 'collision, private counter, redirects, image protection, restart and new-file retention OK')


if __name__ == '__main__':
    exe = Path(sys.argv[1]).resolve(strict=True)
    if len(sys.argv) > 2:
        sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
    stock = Path(sys.argv[3]).resolve(strict=True) if len(sys.argv) > 3 else None
    for edition in ('se', 'vr'):
        with running(exe, edition) as (api, port, token, first, profiles):
            runtime = 'se' if edition == 'se' else 'vr-hardware'
            exercise(api, first, profiles, runtime)
            if stock and edition == 'vr':
                raw = stock.read_bytes()
                assert sha256(raw).hexdigest() == STOCK
                (profiles.parent/'game/openvr_api.dll').write_bytes(raw)
                exercise(api, first, profiles, 'vr-virtual')
