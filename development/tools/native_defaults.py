"""Compile the shared release configuration into the C++ plugin at build time."""
import ast
import json
from pathlib import Path
import sys

source = Path(__file__).resolve().parents[1] / 'src/main/plugin_mo2aibridge/config.py'
constants = {n.targets[0].id: n.value for n in ast.parse(source.read_text('utf-8')).body
             if isinstance(n, ast.Assign) and isinstance(n.targets[0], ast.Name)}


def setting(node):
    if isinstance(node, ast.Dict):
        return {ast.literal_eval(key): setting(value) for key, value in zip(node.keys, node.values)}
    if isinstance(node, ast.Name) and node.id == 'VFS_VERIFY_MAX_PATHS':
        return ast.literal_eval(constants[node.id])
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult):
        return setting(node.left) * setting(node.right)
    if isinstance(node, ast.Call) and ast.unparse(node) == '_seven_zip_candidates()':
        return []  # Resolve installed locations at runtime on the target host.
    return ast.literal_eval(node)


values = setting(constants['DEFAULTS'])
for legacy in ('researchPython', 'sevenZip', 'unpackErrorTail'):
    values.pop(legacy, None)
payload = json.dumps(values, indent=2, sort_keys=True, allow_nan=False)
if ')bridge"' in payload:
    raise ValueError('Reserved raw string delimiter')
Path(sys.argv[1]).write_text('R"bridge(' + payload + ')bridge"\n', encoding='ascii', newline='\n')
