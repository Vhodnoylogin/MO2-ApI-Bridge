# Bridge inventory refactor comparison

Base c452878b97e68e3223ecd72830c8aed065d3d422. Implementation abf95d0d1d8942892b73b122970f2c3da9a2243e. No endpoint added. Compare the tracked src/main/plugin_mo2aibridge tree excluding generated files. 56 to 52 tracked entries including .gitignore, 28 Python files unchanged in count, 9366 to 9313 physical Python lines (7803 to 7782 nonblank non-comment lines). Four small locale sections merged into errors.json. Compared all 172 key/value pairs per language. Reader 598 to 602 lines, Services 234 to 195, i18n 199 to 181.

Both versions passed 35 offline suites, 4 live suites skipped with Python and PyQt6 outside the restricted environment (python -B src/test/run.py --offline). Initial sandbox and system Python runs were not used due to Windows permissions and missing Qt. No native acceptance or release. Next measure actual Qt occupancy and VFS read cost in isolated MO2.

Run the following from the product root using the Qt-enabled offline interpreter and disposable TEMP and TMP under Local/tmp with MO2AIBRIDGE_OFFLINE=1. Compares base Reader and current Reader in the same fake organizer, including card, snapshots and conflict loops. Directory enumeration and origin lookup are synthetic. These numbers do not predict real disk or MO2 latency. Full response equality for 60 inputs, including failure, Unicode and negative limits. Medians of 11 alternating calls at limit 80, in milliseconds.

| Paths | Conflicts | Before | After |
|---|---|---:|---:|
| 1000 root | off | 6.433 | 6.378 |
| 1000 root | on | 6.601 | 6.388 |
| 100000 root | off | 33.168 | 23.680 |
| 100000 root | on | 134.288 | 55.548 |
| 100000 nested | off | 112.727 | 37.571 |
| 100000 nested | on | 207.385 | 62.127 |

Peak traced Python allocation in one call with conflicts and 100000 entries fell from 28518398 to 905134 bytes at root and from 34518890 to 6905088 bytes nested. Fixture inputs preallocated. Not process RSS.

```python
import importlib,sys,os,time,statistics,random,subprocess,types,tracemalloc,gc,inspect
sys.path.insert(0,'src/test')
import fake_mo2
fake_mo2.install()
import common
def module(name, old=False):
    if not old:
        return importlib.import_module(common.NAME+'.'+name)
    m=types.ModuleType(common.NAME+'.baseline_'+name)
    m.__package__=common.NAME
    src=subprocess.check_output(['git','show','c452878b97e68e3223ecd72830c8aed065d3d422:src/main/'+common.NAME+'/'+name+'.py'])
    exec(compile(src,name+'.py','exec'),m.__dict__)
    return m
services=module('services')
old=module('services',True)
for k,v in vars(old.Services).items():
    if inspect.isfunction(v):
        w=getattr(services.Services,k)
        assert v.__name__==w.__name__ and inspect.signature(v)==inspect.signature(w),k
fx=fake_mo2.Fixture()
try:
    o=fx.organizer
    svc=services.Services(o,lambda f,timeout=None:f(),'README.md')
    readers=[module('reading',flag).Reader(svc.ctx,svc.guard) for flag in (True,False)]
    def origins(path):
        if path.endswith('bad'): raise RuntimeError('failed')
        return ['Alpha Mod','B'] if len(path)>=10 and path[-10]<'5' else ['B','Alpha Mod']
    o.getFileOrigins=origins
    from unittest.mock import patch
    with patch('os.walk',lambda root,**kw: [(root,[],files)] if not nested else [(os.path.join(root,"meshes","A"),[],files)]):
        def run(i):
            return readers[i].analyze(query)
        for n,nested in [(0,False),(17,False),(1000,False),(100000,False),(100000,True)]:
            files=['%06d.nif'%i for i in range(0,1000000,1000000//n)][:n] if n else []
            random.Random(42).shuffle(files)
            if n==17: files+=['bad','z.ESP','meta.ini','é.nif']
            for conflicts in ('0','1'):
                for limit in (-2,0,1,80,n,n+20):
                    query=dict(name='Alpha Mod',limit=str(limit),conflicts=conflicts)
                    assert run(0)==run(1),(n,query)
                if n<1000:continue
                query['limit']='80'
                times=[[],[]]
                for j in range(11):
                    for i in (j%2,1-j%2):
                        gc.collect()
                        start=time.perf_counter()
                        run(i)
                        times[i].append((time.perf_counter()-start)*1000)
                print(n,nested,conflicts,[round(statistics.median(t),3) for t in times])
                if n==100000 and conflicts=='1':
                    for i in (0,1):
                        gc.collect()
                        tracemalloc.start()
                        run(i)
                        print('peak',tracemalloc.get_traced_memory()[1])
                        tracemalloc.stop()
    print('60 equal results and facade signatures OK')
finally:
    fx.cleanup()
```
