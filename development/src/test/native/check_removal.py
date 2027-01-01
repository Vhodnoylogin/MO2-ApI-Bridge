"""Remove only our generated private fixture through MO2's own model."""
from pathlib import Path
from uuid import uuid4

PROFILE = 'Bridge Native'
MARKER = b'MO2 Bridge native removal fixture v1\n'


def name(base):
    assert base.parent.parent == Path(__file__).resolve().parents[4]/'target/host-check'
    assert base.name in ('native-test-se','native-test-vr') and base.resolve() == base
    return 'BridgeFixture-' + base.parent.name


def seed(base):
    mod = name(base)
    root = base/'mods'/mod
    root.mkdir()
    (root/'owned.txt').write_bytes(MARKER)
    order = base/'profiles'/PROFILE/'modlist.txt'
    raw = order.read_bytes()
    assert raw.count(b'-Disabled\r\n') == 1
    order.write_bytes(raw.replace(b'-Disabled\r\n', b'-'+mod.encode()+b'\r\n-Disabled\r\n'))


def check(base, request, reader, first):
    from check_changes import idle
    mod = name(base)
    target = base/'mods'/mod
    marker = target/'owned.txt'
    assert marker.resolve() == marker and marker.read_bytes() == MARKER
    assert {p.name for p in target.iterdir()} <= {'owned.txt','meta.ini'}
    before = (base/'profiles'/PROFILE/'modlist.txt').read_bytes()
    plugins = (base/'profiles'/PROFILE/'plugins.txt').read_bytes()
    idle(request,PROFILE)
    bound = dict(expectedProfile=PROFILE,expectedInstance=first['instanceId'],expectedServerBootId=first['serverBootId'])
    preview = dict(bound,action='remove',mod=mod,paths=['owned.txt'])
    reader('mods/remove',{},403)
    request('mods/preview',dict(preview,active=False),400)
    inquiry = request('mods/preview',preview)
    assert not inquiry['applied'] and inquiry['changedTargets'] == [mod] and inquiry['card']['files'] in (1,2)
    assert inquiry['modlistSaved'] and inquiry['pluginsSaved'] and inquiry['card']['archiveOnDisk'] is False,inquiry
    danger = request('mods/remove',dict(bound,mod=mod))
    assert not danger['applied'] and danger['reason']=='danger'
    assert danger['card'] == inquiry['card'] and danger['reversal']==inquiry['reversal']
    body = dict(bound, mod=mod, operationId=uuid4().hex, iUnderstandTheRisk='yes-I-read-the-docs-and-accept-irreversible-changes')
    request('mods/remove',dict(body,operationId=uuid4().hex,mod='../'+mod),400)
    assert marker.read_bytes() == MARKER and (base/'profiles'/PROFILE/'modlist.txt').read_bytes()==before
    reply = request('mods/remove',body)
    assert reply['applied'] and reply['removalComplete'] and not target.exists(), {k:v for k,v in reply.items() if k not in ('operation','pluginsBefore','setupBefore','card')}
    assert reply['nativeRemoval']['confirmationAccepted'] and reply['nativeRemoval']['folderAbsent']
    assert reply['otherModsPreserved'] and reply['otherPluginsPreserved'] and reply['pluginsPersisted'] and reply['profilePersisted']
    assert reply['archiveKept'] and reply['undo'] is None and request('mods/remove',body)==reply
    assert (base/'profiles'/PROFILE/'plugins.txt').read_bytes()==plugins
    initial = before.decode('utf-8-sig').splitlines()
    updated = (base/'profiles'/PROFILE/'modlist.txt').read_text('utf-8-sig').splitlines()
    assert [s for s in initial if s!='-'+mod]==updated,(initial,updated)
    print('Native removal confirmed exactly once, other mods, plugin states, order and disk verified',flush=True)
