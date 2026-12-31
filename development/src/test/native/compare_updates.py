"""Run deterministic update decisions on artificial Nexus file lists, entirely offline."""
from collections import Counter
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from random import Random
import json
import subprocess
import sys

source = Path(__file__).resolve().parents[2] / 'main/plugin_mo2aibridge/updatepolicy.py'
spec = spec_from_file_location('reference', source)
ref = module_from_spec(spec)
spec.loader.exec_module(ref)

roles = ('Main file 1.0', 'The main v2.0.1', 'JContainers VR', 'JContainers SE',
         'Patch v1', 'Patch V1.2', 'Патч для сервера', 'Патч для игры', 'a2k',
         'Textures 2K', 'textures 4k', 'Textures 2K 1.5.1', 'Патч CBBE', 'Патч 3BA',
         'Патч BHUNP', 'Body UNP', 'Body CBBE', 'Body HIMBO', 'Body CBBE v2.1.0',
         'Fix Steam AE', 'Fix GOG SE', 'Fix VR', 'Fix GOG VR', 'Fix Steam VR',
         '4K', '0.0.1.2', 'mod_and_fix', 'Работа 0.1', '精度 2K', '3BBB')
archives = ('SSE-1-1-1-1611414927.7z', 'v1.1 2026-09-05T12-53Z Test.zip',
            'no_timestamp', 'name 2024-02-29T00-00Z.zip', 'FO-1234567890.ZIP')
time = 1735625880
day = 86400


def cases():
    rng = Random(3217)
    for _ in range(2048):
        files, ids, names = [], [], []
        for i in range(rng.randrange(28)):
            category = rng.choice(('old', 'main', 'main', 'update', 'archived', 'optional',
                                   'miscellaneous', 'deleted', '0'))
            version = rng.choice(('', '2', '1', '3.3.3', '1.0.0-beta', 'unknown'))
            moment = rng.choice((0, time, time-1, time-day, time-day-1, time+day, time-9*day, time+3*day))
            archive = f'name-{i}-1-{moment}.zip'
            files.append(dict(name=rng.choice(roles), fileName=archive, fileId=i+1,
                              version=version, time=moment, category=category))
            if rng.randrange(5) == 0:
                ids.append(i+1)
            if rng.randrange(7) == 0:
                names.append(archive)
        installed = rng.choice((None, time-day, time, time-4*day))
        yield dict(files=files, ids=ids, names=names, installed=installed, archive=rng.choice(archives),
                   limit=rng.choice((1, 2, 3, 4)), disk=rng.choice((installed, None, time-day-1)))


def compare(exe):
    rows = list(cases())
    payload = ''.join(json.dumps(row, ensure_ascii=False)+'\n' for row in rows).encode()
    result = subprocess.run([str(Path(exe).resolve())], input=payload, stdout=subprocess.PIPE, check=True, timeout=60)
    decisions = Counter()
    for i, (row, output) in enumerate(zip(rows, result.stdout.splitlines(), strict=True)):
        current = json.loads(output)
        expected = ref.decide(row['files'], set(row['ids']), set(row['names']), row['installed'], row['limit'],
                              row['disk'] or 0)
        expected['arc'] = ref.arc_time(row['archive']) or 0
        if current != expected:
            raise AssertionError((i, {k: (expected.get(k), current.get(k)) for k in expected
                                      if expected[k] != current.get(k)}))
        decisions[current['why']] += 1
    assert len(decisions) >= 9, decisions
    print('Equal update verdicts and full evidence', sum(decisions.values()), sorted(decisions.items()))


if __name__ == '__main__':
    compare(sys.argv[1])
