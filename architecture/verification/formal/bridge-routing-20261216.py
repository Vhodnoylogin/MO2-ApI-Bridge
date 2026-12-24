"""Run from mo2-api-bridge. Baseline inspection plus optional binding correspondence."""
import ast,subprocess
base='b3cfd485b166885d299ca29ee748a603db37fd5d'
def source(name):
 return ast.parse(subprocess.check_output(['git','show',base+':src/main/plugin_mo2aibridge/'+name+'.py']))
facade={a.targets[0].id:a.value.args[0].value for a in ast.walk(source('services')) if isinstance(a,ast.Assign) and isinstance(a.value,ast.Call) and ast.unparse(a.value.func)=='_delegate'}
facade.update(refresh='modops.refresh',session='_session',windows_modals='_windows_modals',operation_status='_operation_status')
old={}
for a in ast.walk(source('routes')):
 if isinstance(a,ast.Assign) and isinstance(a.value,ast.Dict):
  for k,v in zip(a.value.keys,a.value.values):
   old[(a.targets[0].id,k.value)]=(facade[v.attr],k.value=='/vfs/verify')
planned={}
for line in """GET
ping reader.ping
session _session
operations _operation_status
api reader.api
mods reader.mods
mod reader.mod
analyze reader.analyze
profiles reader.profiles
profiles/capabilities profileops.capabilities
plugins reader.plugins
vfs reader.vfs
origins reader.origins
resolve reader.resolve
dirs reader.dirs
procs launcher.procs_list
windows launcher.windows
windows/modals _windows_modals
updates updater.updates
POST
refresh modops.refresh
install installer.install
install/preview install_audit.preview
install/verify install_audit.verify
toggle modops.toggle
plugins/state loadorder.plugins_state
plugins/order loadorder.plugins_order
vfsexport reader.vfsexport
run launcher.run
window launcher.window
mods/priority modops.mods_priority
mods/rename modops.mods_rename
profiles/rename profileops.rename
profiles/clone profileops.clone
profiles/select profileops.select
profiles/local profileops.local_flags
mods/remove modops.mods_remove
FRESH
vfs/verify reader.vfs_verify
analyze/paths reader.analyze_paths""".splitlines():
 if ' ' not in line: mode=line;continue
 path,handler=line.split()
 key=('get' if mode=='GET' else 'post','/'+path)
 assert key not in planned
 planned[key]=(handler,mode=='FRESH')
extension=('post','/analyze/paths')
assert len(old)==36 and extension not in old
assert planned=={**old,extension:('reader.analyze_paths',True)}
print('36 bindings preserved, one fresh extension')

if __name__ == '__main__':
    import sys
    if '--verify' in sys.argv:
        sys.path.insert(0, 'development/src/test')
        import fake_mo2
        fake_mo2.install()
        import common, importlib
        svc_module = importlib.import_module(common.NAME + '.services')
        fx = fake_mo2.Fixture()
        try:
            svc = svc_module.Services(fx.organizer, lambda f, **kw: f(), '')
            get, post, fresh = svc.routes()
            expected = old if '--legacy' in sys.argv else planned
            assert set(fresh) == {p for (_, p), (_, f) in expected.items() if f}
            assert len(get) + len(post) == len(expected)
            for (verb, path), (target, _) in expected.items():
                handler = svc
                for attr in target.split('.'):
                    handler = getattr(handler, attr)
                assert (get if verb == 'get' else post)[path] == handler, path
            print(len(expected), 'live bindings match')
        finally:
            fx.cleanup()
