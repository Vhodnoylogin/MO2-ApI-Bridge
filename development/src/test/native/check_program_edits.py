"""Check the Qt executable editor in a private, unregistered MO2 copy."""
from configparser import RawConfigParser
from pathlib import Path
from uuid import uuid4

NAME, TAKEN, NEW = 'BridgeLocalTool', 'TakenByProfile', 'Программа Bridge'


def seed(base):
    with (base/'profiles/Bridge Проверка/settings.ini').open('ab') as f:
        f.write(f'\r\n[custom_overwrites]\r\n{NAME}=Lower\r\n{TAKEN}=Higher\r\n'
                f'[forced_libraries]\r\n{NAME}\\enabled=false\r\n{NAME}\\libraries\\size=0\r\n'.encode())


def check(base, request, session):
    endpoint = 'programs/edit'
    expected = dict(expectedProfile=session['ping']['profile'], expectedServerBootId=session['serverBootId'],
                    expectedInstance=session['instanceId'], iUnderstandTheRisk='yes-I-read-the-docs-and-accept-irreversible-changes')
    inactive = base/'profiles/Bridge Проверка/settings.ini'
    original = inactive.read_bytes()

    def catalog():
        result = request('programs')
        return {r['title']:r for r in result['programs']}

    def apply(action, title=NAME, **values):
        body = dict(expected, operationId=uuid4().hex, action=action, title=title, **values)
        result = request(endpoint, body)
        assert result['applied'] and result['menuMatches'] and result['action'] == action, ({k:v for k,v in result.items() if k!="operation"},catalog().get(title))
        assert request(endpoint, body) == result
        return result

    start = catalog()
    assert not set(start).intersection({NAME, NEW, TAKEN})
    assert request(endpoint, {'action':'remove', 'title':NAME})['reason'] == 'danger'
    for bad in (dict(action='unknown'), dict(action='add', fields={'binary':'relative.exe'}),
                dict(action='update', fields={'hidden':1}), dict(action='rename', newTitle=NAME.lower()),
                dict(action='remove', title='bad/title')):
        request(endpoint, dict(dict(expected, title=NAME), **bad), 400)
    assert request(endpoint, dict(expected, action='remove',title=NAME))['reason'] == 'notFound'
    assert request(endpoint, dict(expected, action='remove',title='Explore Virtual Folder'))['reason'] == 'restoredByMO2'
    binary = base/'bridge-probe.exe'
    assert binary.is_file()
    fields = dict(binary=str(binary), cwd=str(base), arguments='--test 42', customOverwrite='Higher',
                  steamAppID='489830', ownIcon=True)
    no_dlls = dict(expected, action='add',title=NAME,fields=dict(fields, forcedLibrariesEnabled=False))
    assert request(endpoint, no_dlls)['reason'] == 'emptyForcedLibraries' and NAME not in catalog()
    apply('add', fields=fields)
    item = catalog()[NAME]
    for key, value in fields.items():
        assert (Path(item[key]) == Path(value) if key in ('binary','cwd') else item[key] == value), (key,item)
    assert request(endpoint, dict(expected, title=NAME.lower(), action='add', fields=fields))['reason'] == 'alreadyExists'
    request(endpoint, dict(expected, action='rename',title=NAME,newTitle=TAKEN), 400)
    assert NAME in catalog() and inactive.read_bytes() == original
    apply('update', fields={'arguments':'--preview "Два слова"', 'hidden':True})
    hidden = catalog()[NAME]
    assert hidden['hidden'] and not hidden['visible']
    apply('update', fields={'hidden':False})
    assert apply('rename',newTitle=NEW)['newTitle'] == NEW
    data = catalog()
    assert NAME not in data and data[NEW]['customOverwrite'] == 'Higher' and data[NEW]['forcedLibrariesEnabled'] == item['forcedLibrariesEnabled']
    preview = request('run/preview', dict(expected, binary=NEW))
    assert not preview['started'] and preview['effectiveArguments'] == '--preview "Два слова"'
    assert Path(preview['effectiveBinary']) == binary
    assert b'BridgeLocalTool' not in inactive.read_bytes()
    apply('rename', NEW, newTitle=NAME)
    config = RawConfigParser()
    config.read(inactive, 'utf-8-sig')
    assert config.get('custom_overwrites', NAME) == 'Lower' and config.get('custom_overwrites', TAKEN) == 'Higher'
    assert not config.getboolean('forced_libraries', NAME + '\\enabled')
    assert config.getint('forced_libraries', NAME + '\\libraries\\size') == 0
    apply('remove')
    assert set(catalog()) == set(start)
    print('Program editor add/update/hide/rename/remove, collision, output and DLL settings, replay and preview OK', flush=True)
