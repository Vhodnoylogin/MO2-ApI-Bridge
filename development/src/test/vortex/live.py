"""Opt-in Windows Vortex 2.9.1 test with an isolated synthetic game and deployment.

Use only in a coordinated idle window. No game files, NXM registration or
private Vortex state are required as input. Never point a fixture at a game.
"""
from pathlib import Path
from contextlib import ExitStack
import ctypes
from ctypes import wintypes
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

here = Path(__file__).resolve().parent
sys.path[:0]=[str(here),str(here.parent)]
from check_vortex_state import require, digest, IMAGES, no_vortex, observe, isolated_tree, SUBDIRS, configuration
from check import MESH, plugin
from check_package import unpack, sha


def idle():
    no_vortex()
    processes = subprocess.check_output(['tasklist.exe','/FO','CSV','/NH'],creationflags=subprocess.CREATE_NO_WINDOW)
    for name in ('ModOrganizer','SkyrimVR','SkyrimSE','skse64_loader','sksevr_loader',
                 'SkyrimLaunchQueue','vrserver','vrmonitor','vrcompositor'):
        require(b'"'+name.lower().encode()+b'.exe",' not in processes.lower(),'Busy: '+name)


def protect_settings(stack):
    # Electron's Documents path can come from Windows Known Folders even in
    # E2E mode. Allow reads only while the private instance is running.
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    open_file=kernel.CreateFileW
    open_file.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.c_void_p,
                        wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    open_file.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    for base in (Path(os.environ['USERPROFILE'])/'Documents/My Games',Path(os.environ['LOCALAPPDATA'])):
        for game in ('Skyrim Special Edition','Skyrim VR'):
            if not (base/game).exists():
                continue
            for file in (base/game).iterdir():
                if file.is_file():
                    handle=open_file(str(file),0x80000000,1,None,3,0,None)
                    if handle == wintypes.HANDLE(-1).value:
                        raise ctypes.WinError(ctypes.get_last_error())
                    stack.callback(kernel.CloseHandle,handle)


def run(app, home, extension, game):
    idle()
    home.mkdir(exist_ok=False)
    for part in (*SUBDIRS,'game/Data','stage','home/Documents','roaming/Vortex'):
        (home/part).mkdir(parents=True,exist_ok=True)
    (home/'roaming/Vortex/startup.json').write_text('{"storeVersion":"2.9.1"}')
    data=home/'game/Data'
    # Inert discovery marker, never a runnable image.
    (home/'game'/('SkyrimVR.exe' if game=='skyrimvr' else 'SkyrimSE.exe')).write_bytes(b'Vortex fixture')
    for master in ('Skyrim','Update','Dawnguard','HearthFires','Dragonborn','SkyrimVR'):
        if master != 'SkyrimVR' or game=='skyrimvr':
            (data/(master+'.esm')).write_bytes(plugin())
    for name in ('Lower','Higher','Disabled'):
        file = home/'stage'/name/MESH
        file.parent.mkdir(parents=True)
        file.write_bytes(name.encode())
    (home/'stage/Lower/Example.esp').write_bytes(plugin('Absent.esm'))
    local=home/'local'/('Skyrim VR' if game=='skyrimvr' else 'Skyrim Special Edition')
    local.mkdir()
    (local/'plugins.txt').write_bytes(b'*Example.esp\r\n')
    (local/'loadorder.txt').write_bytes(b'Example.esp\r\n')
    state=home/'state'
    env = dict(os.environ,VORTEX_E2E='1',VORTEX_E2E_HEADLESS='1',ELECTRON_USERDATA=str(state),
        ELECTRON_APPDATA=str(home/'roaming'),ELECTRON_DOCUMENTS=str(home/'home/Documents'),
        ELECTRON_HOME=str(home/'home'),APPDATA=str(home/'roaming'),LOCALAPPDATA=str(home/'local'),
        TEMP=str(home/'temp'),TMP=str(home/'temp'),HOME=str(home/'home'),USERPROFILE=str(home/'home'))
    def command(*args,timeout=45):
        idle()
        # The full app first opens ELECTRON_USERDATA, then additionally opens
        # --user-data when present. Only the CLI needs the explicit option.
        options=[] if '--start-minimized' in args else ['--user-data',str(state)]
        result=subprocess.run([app/'Vortex.exe',*options,*args],env=env,cwd=home,
          capture_output=True,timeout=timeout,creationflags=subprocess.CREATE_NO_WINDOW,
          startupinfo=subprocess.STARTUPINFO(dwFlags=subprocess.STARTF_USESHOWWINDOW,wShowWindow=subprocess.SW_HIDE))
        require(result.returncode==0,'Private Vortex exit '+str(result.returncode)+' '+repr(result.stderr[-420:]))
        for _ in range(20):
            try:
                idle()
                break
            except RuntimeError:
                time.sleep(.4)
        idle()
        return result.stdout.decode('utf8').splitlines()
    def read(*keys):
        lines=command(*(arg for k in keys for arg in ('--get',k)))
        return {k:json.loads(s) for line in lines for k,sep,s in [line.partition(' = ')] if sep and k in keys}
    def put(values):
        args=[]
        def flatten(k,v):
            if isinstance(v,dict):
                for child,value in v.items():
                    flatten(k+'.'+child,value)
            else:
                args.extend(['--set',k+'='+json.dumps(v,separators=(',',':'))])
        for key,value in values.items():
            flatten(key,value)
        for i in range(0,len(args),2):
            require('changed' in command(*args[i:i+2]),'Private settings write failed')
    profile='Bridge31'+game
    for k,v in configuration(home).items():
        if '.installPath.' not in k: put({k:v})
    put({'settings.mods.installPath.'+game:str(home/'stage'),'settings.automation.deploy':False})
    put({'settings.gameMode.discovered.'+game:dict(path=str(home/'game'),pathSetManually=True)})
    put({'settings.mods.activator.'+game:'hardlink_activator','settings.profiles':dict(
        activeProfileId=profile,nextProfileId=profile,lastActiveProfile={game:profile})})
    put({'persistent.profiles.'+profile:dict(id=profile,name=profile,gameId=game,features=dict(local_saves=False,local_game_settings=False),modState={'Lower':{'enabled':False}})})
    expected={'settings.nexus.associateNXM':False,'settings.update.channel':'none',
        'settings.mods.installPath.'+game:str(home/'stage'),
        'settings.gameMode.discovered.'+game+'.path':str(home/'game'),
        'settings.profiles.activeProfileId':profile,'persistent.profiles.'+profile+'.gameId':game}
    cfg=read(*expected,'app.instanceId')
    instance=cfg.pop('app.instanceId',None)
    require(cfg==expected,'Unexpected private paths or settings')
    if instance:
        (home/'stage/__vortex_staging_folder').write_text(json.dumps(dict(instance=instance,gameId=game)))
    (home/'fixture.json').write_text(json.dumps(dict(game=game,id=profile)))
    driver=state/'plugins/bridge-lab'
    driver.mkdir(parents=True)
    shutil.copy2(here/'driver.js',driver/'index.js')
    (driver/'info.json').write_text(json.dumps(dict(name='Private deployment test',author='Bridge',version='1.0.0')))
    loaded=state/'plugins/vortex-bridge'
    pins=unpack(extension,loaded)
    print('Verified ZIP',sha(extension),'in',game,flush=True)
    isolated_tree(home)
    print('Isolated Vortex state confirmed',game,flush=True)
    with ExitStack() as settings:
        protect_settings(settings)
        command('--start-minimized','--profile',profile,timeout=125)
    for name,expected_hash in pins['sha256'].items():
        require(sha(loaded/name)==expected_hash,'Extension changed: '+name)
    log=home/'observations.jsonl'
    require(log.is_file(),'No driver response')
    lines=[json.loads(row) for row in log.read_text('utf8').splitlines()]
    print([row.get('step',row.get('error')) for row in lines],flush=True)
    require(lines[-1].get('step')=='passed','Inspection failed, see observations.jsonl')
    require([row.get('step') for row in lines]==['ready','first','ordered','second','passed'],'Unexpected sequence')
    for entry in lines[2:4]:
        require(entry['orderComplete'] and entry['missingMaster'] and
                entry['observed']==(7 if game=='skyrimvr' else 6),'Incomplete ordered analysis')
    for entry in lines[1:4]:
        row=entry['row']
        name=row['winner']
        sources={m['id']:m for m in row['sources']}
        require(row['prediction']['winner']==name and row['status']=='verified' and
            entry['managerRechecked'] and entry['verified'] and entry['pending'] is False and
            row['sha256']==digest(home/'stage'/name/MESH) and len(sources)==3 and
            sources[name]['sameFile'] and not sources['Disabled']['enabled'] and
            all(v['sha256']==digest(home/'stage'/k/MESH) for k,v in sources.items()),
            'Source evidence mismatch')
    require(os.path.samefile(data/MESH,home/'stage/Lower'/MESH),'Second deployment mismatch')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('application',type=Path)
    parser.add_argument('home',type=Path)
    parser.add_argument('extension',type=Path)
    parser.add_argument('game',choices=['skyrimse','skyrimvr'])
    parser.add_argument('--observe-game',type=Path,action='append',required=True)
    parser.add_argument('--observe-tree',type=Path,action='append',default=[])
    args=parser.parse_args()
    app=args.application.resolve(strict=True)
    for f,sha in IMAGES.items():
        require(digest(app/f)==sha,'Review host version first')
    games=[p.resolve(strict=True) for p in (*args.observe_game,*args.observe_tree)]
    home=args.home.absolute()
    allowed=here.parents[3]/'target'
    require(home.parent==allowed and home.parent.resolve(strict=True)==home.parent and not home.exists(),
        'Use a new direct child of target')
    require(all(not home.is_relative_to(p) for p in (app,*games)),'Workspace overlaps game or host')
    personal=(Path(os.environ['APPDATA'])/'Vortex').resolve(strict=False)
    watched=[*games,personal]
    idle()
    before=observe(watched)
    try:
        run(app,home,args.extension.resolve(strict=True),args.game)
    finally:
        after=observe(watched)
        require(before[0]==after[0],'NXM association changed')
        changed=[str(p) for p in set(before[1])|set(after[1]) if before[1].get(p)!=after[1].get(p)]
        require(not changed,'Monitored data changed: '+str(changed[:8]))
        print(len(after[1]),'personal and game entries checked, NXM unchanged',flush=True)


if __name__=='__main__':
    main()
