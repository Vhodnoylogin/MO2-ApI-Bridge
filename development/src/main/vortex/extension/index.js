'use strict';
const {spawn} = require('node:child_process');
const {randomUUID} = require('node:crypto');
const fs = require('node:fs/promises');
const path = require('node:path');
const {inspect} = require('./snapshot');
const executable = path.join(__dirname, 'bin', 'vortex-bridge.exe');

function analyze(input) {
    return new Promise((resolve,reject) => {
        const child = spawn(executable, ['--inspect'], {
            windowsHide:true, shell:false, cwd:path.dirname(executable), timeout:360000
        });
        const chunks = [];
        let size = 0, detail = '';
        child.on('error', reject);
        child.stdin.on('error', reject);
        child.stdout.on('data', chunk => {
            size += chunk.length;
            if (size > 128 * 1024 * 1024) {
                reject(new Error('Report exceeds 128 MiB'));
                child.kill();
            } else chunks.push(chunk);
        });
        child.stderr.on('data', chunk => { detail = (detail + chunk.toString()).slice(-1024); });
        child.once('close', code => {
            if (code !== 0) return reject(new Error(detail.trim() || 'Native inspection failed'));
            try { resolve(JSON.parse(Buffer.concat(chunks).toString('utf8'))); }
            catch (error) { reject(error); }
        });
        child.stdin.end(JSON.stringify(input));
    });
}

async function saveReport(api, report) {
    const home = await fs.realpath(api.getPath('userData'));
    const directory = path.join(home,'VortexBridge');
    await fs.mkdir(directory, {recursive:true});
    if (path.relative(directory,await fs.realpath(directory)) !== '') throw new Error('Redirected report folder');
    const name = path.join(directory,'latest.json');
    const temp = path.join(directory,randomUUID()+'.tmp');
    try {
        await fs.writeFile(temp, JSON.stringify(report), {flag:'wx',mode:0o600});
        await fs.rename(temp,name);
        return name;
    } finally {
        await fs.rm(temp,{force:true});
    }
}

function init(context) {
    const vortex = require('vortex-api');
    const api = context.api;
    let generation = 0, running = false;
    async function scan() {
        if (running) throw new Error('An inspection is already running');
        running = true;
        try {
            const result = await inspect(api,vortex,analyze,() => generation);
            const file = await saveReport(api,result);
            return {file,report:result};
        } finally { running = false; }
    }
    context.once(() => {
        for (const event of ['profile-will-change','profile-did-change','did-install-mod']) {
            api.events.on(event, () => { generation++; });
        }
        for (const event of ['will-deploy','did-deploy','will-purge','did-purge']) {
            api.onAsync(event, async () => { generation++; });
        }
        // No caller-selected paths, manager changes or launch authority.
        api.events.on('vortex-bridge-inspect', callback => {
            if (typeof callback === 'function') scan().then(r => callback(null,r), err => callback(err));
        });
    });
    context.registerAction('mod-icons',121,'search',{pinned:true},'Vortex Bridge — Research', async () => {
        try {
            const {file,report} = await scan();
            const {counts,profileName,game,research} = report;
            const text = [game+' · '+profileName, 'Verified files: '+(counts.verified || 0),
                'Unmanaged: '+(counts.unmanaged || 0), 'Research findings: '+research.findings.length, '',
                report.deploymentComplete ? 'Manifest checks complete.' : 'Partial deployment evidence. Check the report.',
                '',file].join('\n');
            const answer = await api.showDialog('info','Vortex Bridge',{text},[{label:'Close'},{label:'View report'}]);
            if (answer.action === 'View report') {
                const viewer = spawn(executable,['--view',file], {stdio:'ignore',windowsHide:true,shell:false});
                viewer.on('error', err => api.sendNotification({type:'warning', message:err.message}));
                viewer.unref();
            }
        } catch (error) {
            api.sendNotification({type:'warning',message:'Vortex Bridge: '+error.message});
        }
    });
    return true;
}
module.exports = {default:init};
