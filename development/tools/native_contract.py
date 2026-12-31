"""Extract data constants from the same verified Git blobs used by Python Research.

No upstream module is imported or executed in the build or in the worker.
"""
import ast
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pack_research import PIN, shared_readers


def assignment(files, module, name):
    body = ast.parse(files[f"mo2_readers/{module}.py"]).body
    values = [item.value for item in body if isinstance(item, ast.Assign)
              and len(item.targets) == 1 and getattr(item.targets[0], "id", None) == name]
    value, = values
    return value


def operands(node):
    if isinstance(node, ast.Tuple):
        return ast.literal_eval(node)
    if isinstance(node, ast.BinOp):
        left = operands(node.left)
        if isinstance(node.op, ast.Add):
            return left + operands(node.right)
        if isinstance(node.op, ast.Mult):
            count = ast.literal_eval(node.right)
            if type(count) is int and 1 <= count <= 36:
                return left * count
    raise ValueError("Unexpected PEX operand table")


def generate(repo):
    files = shared_readers(repo)
    op = operands(assignment(files, "pex_format", "OPERANDS"))
    if len(op) != 36 or any(type(x) is not int or not 0 <= x <= 4 for x in op):
        raise ValueError("Review changed Skyrim PEX dialect")
    names = assignment(files, "mo2_profile", "_IMPLICIT_SE_MASTERS")
    if not isinstance(names, ast.Call) or getattr(names.func, "id", None) != "frozenset":
        raise ValueError("Unexpected primary master declaration")
    primaries = sorted(ast.literal_eval(names.args[0]))
    limits = [ast.literal_eval(assignment(files, "bridge_vfs", key)) for key in ("MAX_PATHS", "MAX_PATH_BYTES")]
    if limits != [256, 1024]:
        raise ValueError("Review new VFS bounds before changing the Bridge contract")
    return f"""#pragma once
#include <array>
#include <QSet>
#include <QString>
namespace research {{
inline constexpr char readerVersion[] = {json.dumps(PIN['tag'][1:])};
inline constexpr int pathCountLimit = {limits[0]}, pathByteLimit = {limits[1]};
inline constexpr std::array<int, 36> operandCounts{{{', '.join(map(str, op))}}};
inline const QSet<QString> primaryMasters{{{', '.join(map(json.dumps, primaries))}}};
}}
"""


if __name__ == "__main__":
    Path(sys.argv[2]).write_text(generate(sys.argv[1]), encoding="ascii")
