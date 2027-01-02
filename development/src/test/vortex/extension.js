'use strict';
// Test both sides of the manager/worker boundary. No Vortex package or profile is loaded.
const {strict:assert} = require('node:assert');
const fs = require('node:fs/promises');
const path = require('node:path');
const {inspect} = require(path.resolve(process.argv[2],'snapshot.js'));
const state = {app:{instanceId:'instance'}, settings:{profiles:{},gameMode:{discovered:{}},mods:{activator:{}}},
    session:{base:{activity:{},toolsRunning:{}},plugins:{pluginList:{}}},persistent:{mods:{}},loadOrder:{}};
const api = {store:{getState:()=>state}};
let profile, manifest, staging, pending = false;
const vortex = {
    selectors:{activeGameId:()=>profile.gameId,activeProfile:()=>profile,
        installPathForGame:()=>staging,needToDeploy:()=>pending},
    util:{getApplication:()=>({version:'2.9.1'}),getGame:()=>({getModPaths:r=>({'':path.join(r,'Data')})}),
        getManifest:async()=>manifest,findModByRef:(r,m)=>m[r.id]}
};
async function exercise(root,gameId) {
    staging=path.join(root,'staging');
    const game=path.join(root,gameId), data=path.join(game,'Data');
    await fs.mkdir(staging,{recursive:true});
    await fs.mkdir(data,{recursive:true});
    profile={id:'p',gameId,modState:{a:{enabled:true},b:{enabled:false}}};
    const mod=id=>({id,state:'installed',installationPath:id});
    state.persistent.mods[gameId]={a:{...mod('a'),rules:[{type:'before',reference:{id:'b'}}],
        fileOverrides:[path.join(data,'file.ini')]},b:mod('b')};
    state.settings.gameMode.discovered[gameId]={path:game};
    state.settings.mods.activator[gameId]='hardlink_activator';
    manifest={version:1,gameId,instance:'instance',files:[],stagingPath:staging,targetPath:data,
        deploymentMethod:'hardlink_activator',deploymentTime:10};
    const file=path.join(data,'vortex.deployment.json');
    const store=()=>fs.writeFile(file,JSON.stringify(manifest));
    await store();
    let revision=0;
    const read=fn=>inspect(api,vortex,async snapshot=>{
        assert.equal(snapshot.mods.length,2);
        assert.equal(snapshot.mods[1].enabled,false);
        assert.equal(snapshot.mods[0].rules[0].other,'b');
        assert.deepEqual(snapshot.mods[0].overrides,['file.ini']);
        const result={schema:'vortex-bridge/report/1',instance:'instance',profile:'p',game:gameId};
        if(fn) fn(result);
        return result;
    },()=>revision);
    assert.equal((await read()).managerRechecked,true);
    await assert.rejects(read(()=>revision++),/changed/);
    await assert.rejects(read(()=>manifest.deploymentTime++),/inconsistent/);
    await store();
    await fs.writeFile(file,'{');
    await assert.rejects(read(),SyntaxError);
    await fs.writeFile(file,JSON.stringify({...manifest,version:2}));
    await assert.rejects(read(),/Unsupported/);
    await fs.writeFile(file,JSON.stringify({...manifest,files:[null]}));
    await assert.rejects(read(),/inconsistent/);
    await store();
    await assert.rejects(read(()=>profile.id='new'),/changed/);
    profile.id='p';
    await assert.rejects(read(()=>pending=true),/changed/);
    pending=false;
    await assert.rejects(read(r=>r.game='other'),/identity/);
    state.session.base.activity={deploy:['test']};
    await assert.rejects(read(),/busy/);
    state.session.base.activity={};
    state.settings.profiles.nextProfileId='foreign';
    await assert.rejects(read(),/switch/);
    state.settings.profiles={};
    console.log(gameId,'consistent state and rejection of interleaved changes OK');
}
(async()=>{
    const root=await fs.mkdtemp(path.resolve(__dirname,'../../../../target/js-check-'));
    try { for(const id of ['skyrimse','skyrimvr']) await exercise(root,id); }
    finally { await fs.rm(root,{recursive:true,force:true}); }
})().catch(e=>{console.error(e);process.exitCode=1;});
