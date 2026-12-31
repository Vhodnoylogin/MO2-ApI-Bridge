"""Build-time only. Match Python str.casefold(), including multi-codepoint mappings."""
from pathlib import Path
import sys

entries = []
for code in range(sys.maxunicode + 1):
    value = chr(code)
    folded = value.casefold()
    if value != folded:
        assert len(folded) <= 3
        units = ", ".join(hex(ord(ch)) for ch in folded)
        entries.append(f"{{{hex(code)}, {{{units}}}}},")
Path(sys.argv[1]).write_text("\n".join(entries) + "\n", encoding="ascii")
