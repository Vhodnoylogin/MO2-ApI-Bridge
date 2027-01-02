'use strict';
// Read only the fields accepted by the native adapter. Never serialize the Redux store.
const fs = require('node:fs/promises');
const path = require('node:path');

function requireValue(value, detail) {
    if (!value) throw new Error(detail);
}

function local(value) {
    requireValue(typeof value === 'string' && /^[a-z]:[\\/]/i.test(value), 'Expected a local drive path');
    return path.normalize(value);
}

function relative(root, file) {
    const name = path.isAbsolute(file) ? path.relative(root, file) : file;
    requireValue(name && !path.isAbsolute(name) && !name.includes(':') &&
        !name.split(/[\\/]/).some(s => !s || s === '.' || s === '..'), 'Invalid override path');
    return name.replace(/\\/g, '/');
}

function current(api, {selectors, util}) {
    const state = api.store.getState();
    const game = selectors.activeGameId(state);
    const profile = selectors.activeProfile(state);
    requireValue(['skyrimse', 'skyrimvr'].includes(game) && profile?.gameId === game &&
        profile.id && state.app.instanceId, 'Select a Skyrim SE or VR profile');
    const next = state.settings.profiles.nextProfileId;
    requireValue(!next || next === profile.id, 'Profile switch in progress');
    const {activity, toolsRunning} = state.session.base;
    requireValue(activity && toolsRunning && Object.values(activity).every(group =>
        Array.isArray(group) && !group.length) && !Object.keys(toolsRunning).length, 'Manager is busy');
    const pending = selectors.needToDeploy(state);
    const root = local(state.settings.gameMode.discovered[game]?.path);
    const targets = util.getGame(game).getModPaths(root);
    const staging = local(selectors.installPathForGame(state, game));
    const method = state.settings.mods.activator[game] || null;
    const installed = state.persistent.mods[game];
    const types = new Set(['']);
    const mods = [];
    for (const [id, item] of Object.entries(profile.modState)) {
        requireValue(!item.enabled || installed[id]?.state === 'installed', 'Missing enabled mod: ' + id);
    }
    for (const id of Object.keys(installed).sort()) {
        const mod = installed[id];
        if (mod.state !== 'installed') continue;
        const type = mod.type || '';
        types.add(type);
        const rules = (mod.rules || []).filter(r => ['before', 'after'].includes(r.type)).map(rule => {
            const other = util.findModByRef(rule.reference, installed, {gameId:game, modId:id});
            return {type:rule.type, other:other?.id || null};
        });
        const overrides = (mod.fileOverrides || []).map(file => relative(targets[type], file));
        mods.push({id, type, enabled:profile.modState[id]?.enabled === true,
            name:mod.attributes?.name || id, source:mod.installationPath, rules, overrides});
    }
    const pluginList = state.session.plugins?.pluginList;
    const plugins = Object.entries(state.loadOrder || {}).map(([name,row]) => ({
        name, enabled:row.enabled === true, index:row.loadOrder ?? null,
        native:pluginList?.[name]?.isNative === true, deployed:pluginList?.[name]?.deployed === true,
    })).sort((a,b) => a.name.localeCompare(b.name));
    return {schema:'vortex-bridge/input/1', instance:state.app.instanceId, game, profile:profile.id,
        profileName:profile.name, root, staging, method, pending:typeof pending === 'boolean' ? pending : null,
        mods, plugins, orderKnown:!!(pluginList && state.loadOrder),
        targets:[...types].sort().map(type => ({type, path:targets[type] ? local(targets[type]) : null}))};
}

async function capture(api, vortex) {
    const snapshot = current(api, vortex);
    const before = JSON.stringify(snapshot);
    // Only roots supplied by Vortex may be canonicalized (e.g. a relocated staging junction).
    // Descendants in the inventory are individually checked without following redirects.
    const root = await fs.realpath(snapshot.root);
    const staging = await fs.realpath(snapshot.staging);
    const targets = [];
    for (const {type, path:target} of snapshot.targets) {
        if (!target) {
            targets.push({type, path:null, manifest:null});
            continue;
        }
        const physical = await fs.realpath(target);
        requireValue([root, path.join(root, 'Data')].some(p => path.relative(p, physical) === ''),
            'Destination outside game root or Data');
        const manifest = await vortex.util.getManifest(api, type, snapshot.game);
        const {instance, gameId, deploymentMethod, deploymentTime, stagingPath, targetPath, files} = manifest;
        requireValue(Array.isArray(files), 'Invalid activation manifest');
        const sameTarget = !!(targetPath && stagingPath &&
            path.relative(local(targetPath), target) === '' && path.relative(local(stagingPath), snapshot.staging) === '');
        targets.push({type,path:physical,manifest:{instance,gameId,deploymentMethod,deploymentTime,sameTarget,
            files:files.map(item => ({path:item.relPath, source:item.source, time:item.time,
                redirected:!!item.target, merged:!!item.merged?.length}))}});
    }
    requireValue(JSON.stringify(current(api,vortex)) === before, 'Profile changed while reading manifests');
    return {...snapshot,root,staging,targets};
}

async function inspect(api, vortex, analyze, revision) {
    const generation = revision();
    const input = await capture(api, vortex);
    const result = await analyze(input);
    const after = await capture(api, vortex);
    requireValue(generation === revision() && JSON.stringify(input) === JSON.stringify(after),
        'Manager or deployment changed during inspection. Discarding report.');
    requireValue(result.schema === 'vortex-bridge/report/1' && result.instance === input.instance &&
        result.profile === input.profile && result.game === input.game, 'Wrong native report identity');
    return {...result, managerRechecked:true, capturedAt:new Date().toISOString()};
}
module.exports = {capture, inspect};
