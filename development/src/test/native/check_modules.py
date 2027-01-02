"""Ensure each native product can be built without its sibling's headers."""
import re
from pathlib import Path

root = Path(__file__).resolve().parents[2] / 'main'
generated = {'reader_version.h', 'casefold.inc', 'recommendations.h'}


def check(module):
    folder = root / module
    files = [p for p in folder.rglob('*') if p.suffix in {'.cpp', '.h'}]
    if not files:
        raise ValueError(f'No sources for {module}')
    for path in files:
        for opener, include in re.findall(r'^\s*#\s*include\s*([<"])([^">]+)', path.read_text('utf8'), re.M):
            if '..' in Path(include).parts or Path(include).is_absolute():
                raise ValueError(f'Non-local include in {path}: {include}')
            if module != 'mo2' and re.search('uibase|usvfs|imoinfo|iorganizer|iplugin|QWidget', include, re.I):
                raise ValueError(f'Host-specific include in {path}: {include}')
            if opener == '"' and module == 'common' and not (folder / include).is_file() and include not in generated:
                raise ValueError(f'Unexpected dependency in {path}: {include}')
    print(module, len(files), 'native sources checked')


if __name__ == '__main__':
    check('common')
    check('mo2')
