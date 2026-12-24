# MO2 API Bridge, 16 December 2026

Result: Preserved 36 endpoint bindings, then added fresh POST /analyze/paths. Lean and Z3 models checked before edits, including negative controls. Verified 37 bindings, 35 offline suites passed, 4 live suites skipped. Seven implementation mutants detected. Next: isolated MO2 acceptance and independent release review.

## Traceability

- Original b3cfd485b166885d299ca29ee748a603db37fd5d
- Assignment @journal/bridge-contracts-1216 at 22844cfb8d128ab1fbecfee47af942f1615b07b2
- Models and route oracle d9229e406c0c71770485678e5386446dd4bcd2e6, claim registry c39b8c7baaa500cdfe3af1ce7011669aa8f5f925
- Separate dispatch refactor 2cc8cee1fe210880ce1e0eae48b69a194dc814a9
- Implementation 8a909daf01884a16ce03611bb12514f2a4018b9c
- Interface and symbols c6c6d566e5a06d2ea6675670aa044af7f51c0370

The verified contract is in [the claim note](functional/bridge-paths-20261216.md). The pinned Lean 4.29.1 executable accepted [the model](../verification/formal/bridge-paths-20261216.lean). AGPK formal-verify with Z3 4.16 proved bridge-paths-20261216 before product edits. A resource timeout during immutable replay was retried successfully on the same commit. Receipt 20261216T163334Z-007c8f40793343b8a225f57394404dce.json. Dropping freshness, disk availability, generation equality or native availability gave a counterexample in each case. Solver results concern the model only.

The local agents' first graph scope failed. The next proof and negative Lean control passed. The coordinator rejected the proposed classifier despite the local critic verdict because known absence was treated as unknown. Check the truth table for all 24 combinations in test_vfs_verify.py. The actual implementation was written and checked separately. This record does not certify Workflow 4 delivery, a release, independent final review or native acceptance.

## Observations

Run knowledge/formal/bridge-routing-20261216.py --verify from the checkout with offline Python and PyQt6. Use --legacy at the refactor revision. The pre-edit oracle enumerates all baseline route keys and domain destinations. Both revisions passed src/test/run.py --offline, 35 suites passed, 4 live suites skipped on each. The final 35 tests in test_vfs_verify.py include 14 new cases, local HTTP and 24 combinations of provider, member and stability. No installed MO2 was contacted.

| Scope | Baseline | Refactor | Including extension |
|---|---:|---:|---:|
| Tracked package files | 52 | 51 | 51 |
| Python files | 28 | 27 | 27 |
| Python physical lines | 9313 | 9233 | 9309 |
| Nonblank non-comment Python lines | 7782 | 7720 | 7787 |

Median of 11 timed calls after warmup, same synthetic fake MO2, synthetic directory enumeration, three actual temporary file stats plus parent checks, no HTTP or real MO2 timings. The old full analysis and new three-path query answer different questions. On 1000 entries: 7.345 vs 2.680 ms. On 100000 entries: 79.654 vs 2.420 ms. Origin calls per request fell from 100000 to 3 for the latter. No full analysis acceleration is claimed.

### Benchmark

```python
import sys,importlib,random,time,statistics,os
from unittest.mock import patch
sys.path.insert(0,'src/test')
import fake_mo2
fake_mo2.install()
import common
svc_module=importlib.import_module(common.NAME+'.services')
fx=fake_mo2.Fixture()
try:
 o=fx.organizer
 svc=svc_module.Services(o,lambda f,timeout=None:f(),'')
 get,post,fresh=svc.routes()
 name='Alpha Mod'
 query={'name':name,'paths':['meshes/shared.nif','textures/alpha.dds','Alpha.esp']}
 original=o.getFileOrigins
 def counted(path):
    global calls
    calls+=1
    return original(path)
 o.getFileOrigins=counted
 for n in (1000,100000):
    files=['Alpha.esp']+['file%06d.nif'%i for i in range(n-3)]
    random.Random(42).shuffle(files)
    def walk(root,**kw):
        return [(root,[],files),(os.path.join(root,'meshes'),[],['shared.nif']),(os.path.join(root,'textures'),[],['alpha.dds'])]
    with patch('os.walk',walk):
        jobs=[lambda:get['/analyze']({'name':[name]}),lambda:post['/analyze/paths'](query)]
        samples=[[],[]]
        for j in range(12):
            for i in [j%2,1-j%2]:
                calls=0
                start=time.perf_counter()
                reply=jobs[i]()
                elapsed=(time.perf_counter()-start)*1000
                assert reply['complete'] and calls==(n if i==0 else 3)
                if j:samples[i].append(elapsed)
        print(n,[round(statistics.median(x),3) for x in samples])
finally:
 fx.cleanup()
```

### Failing controls against actual functions, in memory

```python
import sys,unittest,inspect,textwrap
sys.path.insert(0,'src/test')
import test_vfs_verify as t
from unittest.mock import patch
for obj,method,old,new,case in [
(t.vfsverify,'path_observation','origins is not None and member is not None','bool(origins) and bool(member)','path_classifier_truth_table'),
(t.vfsverify,'path_observation','origins[0]','origins[-1]','analysis_preserves_duplicates_and_native_priority'),
(t.vfsverify,'path_observation','if reason:', 'if False:', 'drift_invalidates_whole_batch'),
(t.vfsverify,'loose_member','or _redirected(entry)', '', 'reparse_point_stops_disk_probe'),
(t.service_module.Services,'routes','if endpoint.fresh:',"if endpoint.fresh and path != '/analyze/paths':",'fresh_read_has_no_operation_receipt'),
(t.service_module.reading.Reader,'analyze_paths','for path in paths]', 'for path in distinct]', 'analysis_preserves_duplicates_and_native_priority'),
(t.service_module.reading.Reader,'analyze_paths','self.ctx.expected(body)', 'pass', 'expected_identity_is_checked_before_origins')]:
 fn=getattr(obj,method)
 src=textwrap.dedent(inspect.getsource(fn))
 assert src.count(old)==1
 ns=dict(fn.__globals__)
 exec(src.replace(old,new),ns)
 with patch.object(obj,method,ns[method]):
    res=unittest.TestResult()
    t.VfsVerification('test_'+case).run(res)
    print(case,len(res.failures),len(res.errors))
    assert res.failures and not res.errors
```

### SMT negative controls from workspace root

```python
from z3 import *
src=open('Journal/projects/skyrim-modding/knowledge/formal/bridge-paths-20261216.smt2').read()
for a,b in [('(or priorFresh extension)','priorFresh'),('stable diskOK) (ite','stable) (ite'),('(= epoch0 epoch1)','true'),('(and accepted stable readOK (> providers','(and accepted stable (> providers')]:
 assert a in src
 xs=parse_smt2_string(src.replace(a,b))
 s=Solver();s.add(*list(xs)[:-1]);s.add(Not(xs[-1]));assert s.check()==sat
 print('Counterexample found:',a)
```
