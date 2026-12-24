# Bridge plugin activation readback model

Tags: mo2, verification

Evidence ID `bridge-activation-readback-model-proof`. Obligation `bridge-activation-readback-gate`.

The reviewed model `knowledge/formal/bridge-plugin-state-readback.smt2` has SHA-256 `afa3fda1640b6c872e08cff99f177e0c0c77d72845dc9bf693f53a06745ec651`. The preparation package reran the pinned Z3 4.16.0 worker with the model and three defective alternatives. `receipts/readback-formal.json` in the submission hashes to `583f5e6bad7d9a2b893e53b21a1e2449489318b6244877920c55a34254189b28`. The assumptions are satisfiable. Their conjunction with the negated modeled conclusion is unsatisfiable. All three defective alternatives have counterexamples.

The model bounds mismatch and change counts to observed requested entries and sets every after-state unknown on an observed target departure. It proves the gate and effect/reconciliation classification under those premises. It models the implementation at Bridge Git `bd2052e14b03ea7f66c4fe075171db1930dd8a86`. The native scheduling, exact API responses and side effects require separate evidence. No graph verification using a separately approved Git revision was performed.
