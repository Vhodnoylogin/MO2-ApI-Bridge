"""Compare native installer paths and historical evidence to the original engine."""
from importlib import import_module
from pathlib import Path
from random import Random
import ast
import base64
import json
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from compare_http import pkg

pkg.i18n.set_language('en')
archives = import_module(pkg.__name__ + '.archives')
removal = import_module(pkg.__name__ + '.modremoval')


fomod = import_module(pkg.__name__ + '.fomod')


def mapping(a='Folder/Foo', b='Scripts/Foo.pex'):
    return {'source': a, 'destination': b}


def cases():
    for files in (None, [], False, {}, [1], [None], [dict(mapping(), extra=True)],
                  [mapping(), mapping(b='scripts')], [mapping(), mapping(b=r'SCRIPTS\foo.pex')],
                  [mapping(), mapping(b='scripts/BAR.pex')], [mapping(), mapping(b='x/Fomod/y')],
                  [mapping(b='straße'),mapping(b='STRASSE')]):
        yield dict(files=files)
    for token in ('', None, 10, True, '.', '..', r'C:\Ads', '//server/x', 'a/', 'a//b', 'NUL.esp',
                  'Fu\\..\\7', 'A\x00', 'NUL ', 'lpt².dat', 'CONin$.txt', 'a:/b', 'X/Y ', 'Nul .file',
                  '子/新規é.txt', 'a. ', 'x/.hidden', 'COM1/test', 'meta.ini', 'd/MEta.INI/a',
                  'fomod', 'INI TWEAKS/foo', 'Data/FOMOD/info.xml', 'fomod/ModuleConfig.xml',
                  'fomod/Script.cs', 'fomod/picture.png', 'x.y/z'):
        yield dict(files=[mapping(a=token)])
        yield dict(files=[mapping(b=token)])
    rng = Random(78124)
    for _ in range(400):
        parts = [''.join(rng.choices('AbБвÜ.&x\\* %$1239', k=rng.randrange(1,20))) for _ in range(3)]
        yield dict(files=[mapping(parts[0],parts[1]),mapping(parts[0],parts[2])])
    good = dict(schemaVersion=1, selection=dict(options=['1.0.0']), fomod=['x'], files=[mapping()],
                archiveSha256='A5'*32)
    for change in ({},dict(selection={}),dict(selection=[],fomod=[]),dict(fomod=None),
                   dict(archiveSha256='-0'*32),dict(schemaVersion=2),dict(files=[mapping(a='..')]),
                   dict(files=[]),dict(files=[dict(mapping(),sha256='1'*64)])):
        for keep in (True, False):
            for state in ('metadata-match','unknown'):
                card = dict(mod='Tool',archivePath='archive.7z',installProvenance=dict(good, **change),
                            installProvenanceStatus=dict(state=state))
                yield dict(card=card, keep=keep)


def plans():
    members = ['Wrapper/FoMoD/ModuleConfig.xml','Wrapper/Core/Base.txt','Wrapper/Optional/VR.txt',
               'Wrapper/Core/SKSE/Plugins/Foo.ini','Wrapper/Textures/1.Texture.dds']

    def examples(xml, state=None, options=()):
        if isinstance(xml,str):
            xml = xml.encode()
        for route in ('options','validate','plan'):
            yield dict(route='/fomod/'+route, members=members, states={'alpha.esp':state},
                       options=list(options),xml=base64.b64encode(xml).decode())

    # Reuse the existing corpus without importing its fake MO2 into the native host.
    source = Path(__file__).resolve().parents[1]/'test_inspection.py'
    corpus = [node.value for node in ast.walk(ast.parse(source.read_text('utf-8')))
              if isinstance(node,ast.Constant) and isinstance(node.value,str)
              and node.value.strip().startswith('<config>') and node.value.strip().endswith('</config>')]
    assert corpus
    for xml in corpus:
        for state in ('Active','Inactive','Missing',None):
            for options in [[],['0.0.0'],['0.0.1'],['0.0.0','1.0.0'],['n/a']]:
                yield from examples(xml,state,options)
    for raw in ('<config/>','<config>','<config><extra/><extra/></config>','<wrong/>',
                '<!DOCTYPE config><config/>',b'\xff\x00','<config>'*50+'</config>'*50):
        yield from examples(raw)
    for xml in ['<file source="Core/Base.txt" destination="x"/>',
                '<file source="Core/Base.txt" destination="../abc"/>',
                '<folder source="Missing"/>','<file source="X" destination="/absolute"/>',
                '<file source="Core/Base.txt" destination="a/"/>',
                '<file source="Core/Base.txt" destination="x"/><file source="Optional/VR.txt" destination="X"/>',
                '<folder source="Core" destination=""/><file source="Optional/VR.txt" destination="base.txt" priority="1"/>']:
        yield from examples('<config><requiredInstallFiles>'+xml+'</requiredInstallFiles></config>')
    for mode in ['SelectAny','SelectAll','SelectAtMostOne','SelectAtLeastOne','SelectExactlyOne','Other']:
        doc = f'''<config><moduleName>Пример &amp; A</moduleName>
        <installSteps><installStep name="Test"><optionalFileGroups><group type="{mode}"><plugins>
        <plugin name="A"><description>長い</description>
        <typeDescriptor><dependencyType><defaultType name="NotUsable"/><patterns>
        <pattern><dependencies><fileDependency file="alpha.esp" state="Missing"/></dependencies>
        <type name="Optional"/></pattern></patterns></dependencyType></typeDescriptor>
        <conditionFlags><flag name="A">yes</flag></conditionFlags>
        <files><folder source="Core" destination="" installIfUsable="true" /></files></plugin>
        <plugin name="B"><typeDescriptor><type name="Required"/></typeDescriptor>
        <conditionFlags><flag name="A">no</flag></conditionFlags>
        <files><file source="Optional/VR.txt" alwaysInstall="1"/></files></plugin>
        </plugins></group></optionalFileGroups></installStep></installSteps>
        <conditionalFileInstalls><patterns><pattern><dependencies operator="Or">
        <flagDependency flag="A" value="yes"/><fileDependency file="α.ESP" state="Active"/>
        </dependencies><files><folder source="Textures" destination="Textures"/></files>
        </pattern></patterns></conditionalFileInstalls></config>'''
        for state in ['Missing',None,'Active']:
            for options in [[],['0.0.0'],['0.0.1'],['0.0.0','0.0.1']]:
                yield from examples(doc.encode('utf-16'),state,options)


def decisions(row):
    try:
        root = fomod.parse(base64.b64decode(row['xml']))
    except ValueError:
        return dict(rejected=True)
    path = 'Wrapper/FoMoD/ModuleConfig.xml'
    inspect = row['route']=='/fomod/options'
    plan = row['route']=='/fomod/plan'
    info, files, problems = fomod.choices(root,row['states'],set() if inspect else set(row['options']),describe=not plan)
    observed = {k:row['states'].get(v) for k,v in fomod.references(root).items()}
    if inspect:
        return dict(configs=[dict(info,path=path,observedPlugins=observed)])
    result = dict(selection=dict(config=path,options=row['options']),observedPlugins=observed,problems=problems)
    if not plan:
        return dict(result,valid=not problems,config=info)
    mappings = []
    if not problems:
        try:
            mappings = fomod.mappings(files,{k.lower():k for k in row['members']},'Wrapper/')
        except ValueError as exc:
            problems.append(str(exc))
    return dict(result,files=mappings,resolved=not problems)


def expected(row):
    if 'xml' in row:
        return decisions(row)
    if 'card' in row:
        return removal.removal_reversal(row['card'], row['keep'])
    try:
        return dict(files=archives.selection_mappings(row['files']))
    except archives.SelectionError as exc:
        return dict(reason=exc.reason, index=exc.index)


def check(tool):
    tests = [*cases(), *plans()]
    raw = ''.join(json.dumps(row,allow_nan=False)+'\n' for row in tests).encode()
    output = subprocess.run([tool, Path(pkg.__file__).parent/'locale'],input=raw,stdout=subprocess.PIPE,check=True,timeout=45).stdout
    for test, result in zip(tests,output.splitlines(),strict=True):
        reference = expected(test)
        if reference != json.loads(result):
            from difflib import unified_diff
            lines=lambda d:json.dumps(d,ensure_ascii=False,sort_keys=True,indent=2).splitlines()
            raise AssertionError((test.get('route'),list(unified_diff(lines(reference),lines(json.loads(result))))[:18]))
    print(len(tests),'installer path, FOMOD and reversal checks passed')


if __name__ == '__main__':
    check(Path(sys.argv[1]).resolve())
