# MO2 API Bridge static review, 2026-12-16

Source cf4620f825c30126dbc0a1388b993b3a4e91beae. Scope src/main/plugin_mo2aibridge, 28 Python modules, 9366 physical lines. No runtime edits.

1. reading.py Reader.analyze lines 325-393. Count wins and losses separately and retain only the first limit records per side in traversal order. Keep exact attempted, failed, plugin and partial results. For large inventories and small positive limits use heapq.nsmallest for the lexical sample. Keep negative slice semantics and test zero, negative, equal and oversized limits. Do not skip origin checks when reporting full counts.
2. Services lines 131-234. 33 forwarding methods including a private helper. Bind only signature-compatible methods explicitly in the constructor. Keep facade names, defaults, replacement behavior and routes.build contract. Check direct calls and fake service injection. Keep routing separate.
3. profiles.py and profileui.py are a possible single module with separate ProfileOps and injectable native adapter. Keep lazy Qt imports. Only merge after reducing the adapter and checking test imports. Avoid growing loadorder.py (1004 lines) or merging policy into transport.

Local synthetic sample benchmark. Python timeit minimum of five runs of five calls, shuffled meshes/{i:07}.nif paths with random.Random(42), k=80. Sorted slice vs nsmallest in ms for 1000 paths 0.039 vs 0.066, for 100000 paths 15.05 vs 5.22. Results equal. No MO2 timing. Next measure total Qt time and peak memory with conflicts on and off, including partial origin failures.

Proposal only: add read-only POST /analyze/paths for one mod and a bounded list of relative paths. Return per-path providers, membership, winner and explicit unknowns with before/after profile identity. Reject traversal and stale identity. No full inventory claim or changes. Reviewed 28 Python files (9366 lines). Next: validate parity and Qt cost for bounded samples before refactoring.
Validate with missing, contested and Unicode paths, an identity change during collection and inaccessible origins. Reuse VFS lookup semantics where applicable. Do not infer mod membership solely from a winning provider.
