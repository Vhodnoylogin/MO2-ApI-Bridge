'use strict';
// Exercise the packaged action, worker pipe, saved report and CLI together.
// The host facade lives outside the unmodified extension tree.
const fs=require('node:fs/promises');
const path=require('node:path');
const {EventEmitter}=require('node:events');
const {strict:assert}=require('node:assert');
const {execFileSync}=require('node:child_process');
const {createHash}=require('node:crypto');

const archive=path.resolve(process.argv[2]);
const mod={id:'Example',installationPath:'Example 1',state:'installed'};
const plugin='Demo.esp';
const mesh='meshes/Тест/Example.nif';
const gameId='skyrimse';
const activation='hardlink_activator';
const state={
    app:{instanceId:'instance'},
    session:{base:{toolsRunning:{},activity:{}},plugins:{pluginList:{}}},
    settings:{profiles:{},gameMode:{discovered:{}},mods:{activator:{[gameId]:activation}}},
    persistent:{mods:{[gameId]:{Example:mod}}},loadOrder:{}
};
const profile={name:'Тест',id:'profile',gameId,modState:{Example:{enabled:true}}};
const sha=chunk=>createHash('sha256').update(chunk).digest('hex');

async function exercise(dir) {
    const game=path.join(dir,'game'), data=path.join(game,'Data');
    const user=path.join(dir,'UserData'), staging=path.join(dir,'Mods');
    const original=path.join(dir,'old-location'), roaming=path.join(dir,'old-user-data');
    const dest=path.join(data,mesh), source=path.join(staging,mod.installationPath,mesh);
    const apiFolder=path.join(dir,'node_modules/vortex-api');
    const ext=path.join(dir,'extension');
    for (const folder of [path.dirname(dest),path.dirname(source),user,apiFolder])
        await fs.mkdir(folder,{recursive:true});
    await fs.symlink(staging,original,'junction');
    await fs.symlink(user,roaming,'junction');
    let userPath=roaming;
    await fs.cp(archive,ext,{recursive:true});
    const image=path.join(ext,'bin/vortex-bridge.exe');
    await fs.writeFile(path.join(apiFolder,'index.js'),"module.exports=globalThis.host;");
    await fs.writeFile(source,'example');
    await fs.link(source,dest);
    state.settings.gameMode.discovered[gameId]={path:game};
    const tag=path.join(data,'vortex.deployment.json');
    const manifest={version:1,instance:'instance',deploymentMethod:activation,gameId,
        stagingPath:original,targetPath:data,deploymentTime:Date.now(),files:[
            {relPath:mesh,source:mod.installationPath, time:Math.floor((await fs.stat(source)).mtimeMs/1000)*1000}
        ]};
    await fs.writeFile(tag,JSON.stringify(manifest));
    let pending=false;
    globalThis.host={
        selectors:{activeProfile:()=>profile,activeGameId:()=>gameId,
            needToDeploy:()=>pending,installPathForGame:()=>original},
        util:{getGame:()=>({getModPaths:()=>({'':data})}), getApplication:()=>({version:'2.9.1'}),
            getManifest:async()=>JSON.parse(await fs.readFile(tag))}
    };
    const events=new EventEmitter();
    const notifications=[];
    let result,action;
    const api={events,store:{getState:()=>state},getPath:key=>{assert.equal(key,'userData');return userPath;},
        showDialog:async(kind,title,body)=>{assert.equal(kind,'info');result=body.text;return {action:'Close'};},
        onAsync:(key,fn)=>events.on(key,fn), sendNotification:m=>notifications.push(m)};
    const ctx={api,once:cb=>cb(),registerAction:(section,id,icon,opts,t,cb)=>{
        assert.equal(section,'mod-icons');
        assert.match(t,/Vortex Bridge/);
        action=cb;
    }};
    assert.equal(require(ext).default(ctx),true);
    const request=()=>new Promise((ok,no)=>events.emit('vortex-bridge-inspect',(e,r)=>e?no(e):ok(r)));
    const latest=path.join(user,'VortexBridge','latest.json');
    await action();
    assert.deepEqual(notifications,[]);
    assert.ok(result.includes(latest));
    const alias=path.join(roaming,'VortexBridge','latest.json');
    assert.equal(await fs.realpath(alias),latest);
    userPath=user; // subsequent inspections use the physical location
    const first=JSON.parse(await fs.readFile(latest));
    assert.equal(first.files[0].winner,'Example');
    assert.equal(first.managerRechecked,true);
    assert.equal(first.hostVersion,'2.9.1');
    assert.equal(first.files[0].sha256,sha('example'));
    const query=JSON.parse(execFileSync(image,['--file',latest,mesh.toUpperCase()],{windowsHide:true}));
    assert.deepEqual(query.file,first.files[0]);
    const bytes=await fs.readFile(latest);
    state.session.base.toolsRunning={app:1};
    await assert.rejects(request(),/busy/);
    state.session.base.toolsRunning={};
    const inProgress=request();
    await assert.rejects(request(),/already/);
    events.emit('will-deploy');
    await assert.rejects(inProgress,/changed/);
    assert.deepEqual(await fs.readFile(latest),bytes);
    pending=true;
    const stale=(await request()).report;
    assert.equal(stale.files[0].status,'pending');
    assert.equal(stale.files[0].winner,null);
    pending=false;
    await fs.unlink(dest);
    await fs.writeFile(dest,'external');
    state.session.plugins.pluginList[plugin]={isNative:false,deployed:false};
    state.loadOrder[plugin]={enabled:true,loadOrder:7};
    const changed=(await request()).report;
    assert.equal(changed.files[0].status,'modified');
    assert.equal(changed.deploymentComplete,false);
    assert.equal(changed.plugins[0].index,7);
    assert.equal(changed.pluginOrder.complete,false);
    assert.deepEqual(await fs.readdir(path.dirname(latest)),['latest.json']);
    assert.deepEqual(JSON.parse(await fs.readFile(alias)),changed);
    assert.equal((await fs.readFile(dest,'utf8')),'external');
    assert.equal((await fs.readFile(source,'utf8')),'example');
    assert.deepEqual(JSON.parse(await fs.readFile(tag)),manifest);
    console.log('Real worker, CLI, host action, stale reads, relocated user data and staging, external edit and output ownership OK');
}
(async()=>{
    const dir=await fs.mkdtemp(path.resolve(__dirname,'../../../../target/host-check-'));
    try {await exercise(dir);}
    finally {
        assert.equal(await fs.realpath(dir),dir);
        for (const name of ['old-location','old-user-data'])
            await fs.rm(path.join(dir,name),{force:true});
        await fs.rm(dir,{recursive:true,force:true});
    }
})().catch(e=>{console.error(e);process.exitCode=1;});
