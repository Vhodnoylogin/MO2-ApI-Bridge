"""Native-only installation and undo on a private disposable MO2 instance."""
import hashlib
from pathlib import Path
from urllib.parse import urlencode
import uuid
import zipfile

import common

common.need_live()
_, ping = common.call('GET', '/ping')
root = Path(ping['downloads'])
name = 'BridgeProbe' + uuid.uuid4().hex
archive = root / (name + '-101-1-0.zip')
meta = Path(str(archive) + '.meta')
target = Path(ping['modsPath']) / name
assert not target.exists() and not meta.exists()
with zipfile.ZipFile(archive, 'x') as z:
    z.writestr('Core/payload.txt', 'test')
    z.writestr('Other/extra.txt', 'excluded')
    z.writestr('fomod/ModuleConfig.xml', '<config><requiredInstallFiles><file source="Core/payload.txt" destination="textures/payload.txt"/></requiredInstallFiles><moduleDependencies>'
               '<fileDependency file="Skyrim.esm" state="Active"/></moduleDependencies></config>')
game = ping['game']
with meta.open('x') as stream:
    stream.write(f'[General]\nmodID=101\nfileID=123\ngameName={game}\nversion=1.0\nrepository=Nexus\ninstalled=false\n')
body = dict(name=name, archive=str(archive), archiveSha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
            files=[dict(source='Core/payload.txt', destination='textures/payload.txt')],
            selection={'option': 'Core'})


def request(route, data, expected=200):
    status, result = common.call('POST', route, data)
    assert status == expected, (status, result)
    print(route, status, flush=True)
    return result


code, analysis = common.call('GET', '/fomod/options?' + urlencode({'archive': str(archive)}))
assert code == 200, analysis
assert analysis['archiveSha256'] == body['archiveSha256']
assert analysis['configs'][0]['moduleSatisfied'] is True
choices = request('/fomod/validate', dict(archive=str(archive), archiveSha256=body['archiveSha256'],
                                           options=[], expectedProfile=ping['profile']))
assert choices['valid'] and 'files' not in choices
plan = request('/fomod/plan', choices)
assert plan['resolved'] and plan['files'] == body['files'] and not target.exists()
body['selection'] = plan['selection']
for invalid in [dict(paths=['']), dict(mode='merge'), dict(mode='replace'), dict(native=False),
                dict(archiveSha256='0' * 64)]:
    request('/install', dict(body, **invalid), 400)
assert request('/install/preview', body)['ready'] and not target.exists()
installed = request('/install', body)
assert installed['installationComplete'], installed
assert (target / 'textures/payload.txt').read_bytes() == b'test'
assert not (target / 'Other/extra.txt').exists()
assert request('/install/verify', body)['verified']
assert not request('/install/preview', body)['ready']
undo = installed['undo']
assert undo['route'] == '/mods/remove' and undo['body']['mod'] == name
ack = {'iUnderstandTheRisk': 'yes-I-read-the-docs-and-accept-irreversible-changes'}
removed = request(undo['route'], dict(undo['body'], **ack))
assert removed['applied'] and not target.exists()
plan = removed['undo']
assert plan['route'] == '/install' and plan['body']['files'] == body['files']
assert request(plan['route'], plan['body'])['installationComplete']
assert request('/install/verify', body)['verified']
assert request('/mods/remove', dict(ack, mod=name))['applied'] and not target.exists()
assert hashlib.sha256(archive.read_bytes()).hexdigest() == body['archiveSha256']
archive.unlink()
meta.unlink(missing_ok=True)
print('Verified native install, removal, recorded selection and reinstallation')
