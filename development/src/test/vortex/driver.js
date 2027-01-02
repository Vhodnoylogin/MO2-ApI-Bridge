'use strict';
// Test-only Vortex extension. All state belongs to a new private E2E instance.
// No manager or game launch, downloads, account or NXM calls.
const fs = require('fs');
const p = require('path');
const v = require('vortex-api');
const lab = p.resolve(__dirname,'../../..');
const info = JSON.parse(fs.readFileSync(p.join(lab,'fixture.json')));
const pause = ms => new Promise(resolve=>setTimeout(resolve,ms));
const log = entry => fs.appendFileSync(p.join(lab,'observations.jsonl'),JSON.stringify(entry)+'\n');

async function exercise(api) {
    const state = () => api.store.getState();
    const write = (key,...args) => api.store.dispatch(v.actions[key](...args));
    const check = (test,message) => { if (!test) throw new Error(message); };
    const {game,id} = info;
    const root = p.join(lab,'game'), stage = p.join(lab,'stage');
    check(process.env.VORTEX_E2E === '1' && process.env.ELECTRON_USERDATA === p.join(lab,'state') &&
        api.getPath('userData') === p.join(lab,'state') && state().settings.nexus.associateNXM === false &&
        ['skyrimse','skyrimvr'].includes(game), 'Fixture is not isolated');
    log({step:'ready',game});
    const safe = () => {
        check(state().settings.gameMode.discovered[game]?.path === root &&
            v.selectors.installPathForGame(state(),game) === stage &&
            state().settings.profiles.activeProfileId === id && state().settings.nexus.associateNXM === false,
            'Private game selection changed');
    };
    safe();
    const marker=p.join(stage,'__vortex_staging_folder');
    if (!fs.existsSync(marker)) fs.writeFileSync(marker,JSON.stringify({instance:state().app.instanceId,gameId:game}));
    const modState={};
    for (const [i,name] of ['Lower','Higher','Disabled'].entries()) {
        const rules=name==='Higher'?[{type:'after',reference:{id:'Lower'}}]:[];
        write('addMod',game,{id:name,state:'installed',installationPath:name,type:'',rules,
            attributes:{name,version:'1'}});
        modState[name]={enabled:name!=='Disabled',enabledTime:1798673000000+i};
    }
    write('setProfile',{id,gameId:game,name:id,features:{local_saves:false,local_game_settings:false},modState});
    await pause(1200);

    const inspect = () => new Promise((ok,no)=>api.events.emit('vortex-bridge-inspect',
        (err,value)=>err?no(err):ok(value)));
    const deploy = async (change=false) => {
        safe();
        // Keep the private fixture setup activity open through deploy. Vortex
        // suppresses baking the real user's My Games INIs during this activity.
        write('startActivity','installing_dependencies','bridge-fixture');
        try {
            if (change) {
                write('setProfile',{...state().persistent.profiles[id],modState:{
                    ...modState,Higher:{enabled:false,enabledTime:1798673000008}}});
                await pause(700);
            }
            await new Promise((ok,no)=>api.events.emit('deploy-mods',err=>err?no(err):ok(),id));
        } finally { write('stopActivity','installing_dependencies','bridge-fixture'); }
        await pause(2500);
        safe();
    };
    const one = async (step,expected,ordered=false) => {
        const {file,report} = await inspect();
        const row=report.files.find(r=>r.path.toLowerCase() === 'data/meshes/тест/demo.nif');
        const saved=JSON.parse(fs.readFileSync(file));
        const source=fs.statSync(p.join(stage,expected,'meshes','Тест','demo.nif'),{bigint:true});
        const visible=fs.statSync(p.join(root,'Data','meshes','Тест','demo.nif'),{bigint:true});
        check(source.dev === visible.dev && source.ino === visible.ino, 'Unexpected fixture hard link');
        log({step,instance:report.instance,profile:report.profile,game:report.game,method:report.method,
            pending:report.pending,managerRechecked:report.managerRechecked,counts:report.counts,issues:report.issues,
            plugins:report.plugins,observed:report.research.observed.active,pluginIds:Object.keys(state().session.plugins?.pluginList||{}),
            row,verified:JSON.stringify(saved)===JSON.stringify(report),findingCount:report.research.findings.length,
            orderComplete:report.pluginOrder.complete,
            missingMaster:report.research.findings.some(f=>JSON.stringify(f).toLowerCase().includes('absent.esm'))});
        if (ordered) {
            const plugin=report.plugins.find(item=>item.name.toLowerCase()==='example.esp');
            check(plugin?.enabled && plugin.deployed && plugin.index===0 && report.pluginOrder.complete,
                'Expected the explicit order reported by Vortex');
            check(report.research.findings.some(f=>JSON.stringify(f).toLowerCase().includes('absent.esm')),
                'Missing master was not detected');
        }
        check(report.game === game && report.profile===id && report.managerRechecked && row &&
            row.winner===expected && saved.capturedAt===report.capturedAt,'Unexpected winner: '+step);
    };
    await deploy();
    await one('first','Higher');
    const orderPlugin = async () => {
        safe();
        // Set an explicit position through the host's Gamebryo plugin API.
        // A newly discovered plugin can initially be enabled at index -1.
        check(api.events.emit('set-plugin-list',['Example.esp'],true),'No ordering handler');
        await pause(1100);
        safe();
    };
    await orderPlugin();
    await one('ordered','Higher',true);
    await deploy(true);
    await orderPlugin();
    await one('second','Lower',true);
    log({step:'passed'});
}
module.exports={default:ctx=>{
    ctx.once(()=>{setTimeout(async()=>{
        const quit=()=>v.util.getApplication().quit();
        const timer=setTimeout(()=>{log({error:'timeout'});quit()},85000);
        try { await exercise(ctx.api); }
        catch(error) {
            log({error:String(error.stack||error).slice(0,2000)});
        } finally {clearTimeout(timer);quit();}
    },9000);});
    return true;
}};
