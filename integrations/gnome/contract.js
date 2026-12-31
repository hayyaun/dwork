// SPDX-License-Identifier: GPL-2.0-or-later
// Dwork's public contract; no GNOME Shell dependencies.
const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
const HOST_STATES = new Set(['active', 'reloading', 'activating', 'deactivating', 'inactive', 'failed', 'missing']);
const MAX_ERROR = 4096;
export const MAX_OUTPUT = 4 * 1024 * 1024;

const record = value => value !== null && typeof value === 'object' && !Array.isArray(value);
const count = value => Number.isSafeInteger(value) && value >= 0;
const pair = (value, ...keys) => record(value) && keys.every(key => count(value[key]));
const absolute = path => typeof path === 'string' && path.startsWith('/') && !path.includes('\0');
const validName = name => typeof name === 'string' && NAME.test(name) && !/[\r\n]/.test(name);

function hostCounts(services) {
    if (!Array.isArray(services) || !services.every(item => record(item) &&
        ['name', 'driver', 'unit', 'state'].every(key => typeof item[key] === 'string' && item[key])))
        throw new Error('Invalid Dwork host service status.');
    return {
        active: services.filter(item => item.state === 'active').length,
        total: services.length,
        unknown: services.filter(item => !HOST_STATES.has(item.state)).length,
    };
}

export function parseInventory(raw) {
    const snapshot = JSON.parse(raw);
    if (!record(snapshot) || snapshot.schema_version !== 1 || snapshot.scope !== 'registered' ||
        !record(snapshot.docker) || !Array.isArray(snapshot.workspaces))
        throw new Error('Unsupported Dwork registered inventory (expected JSON schema version 1).');
    const seen = new Set();
    const workspaces = snapshot.workspaces.map(row => {
        if (!record(row) || !validName(row.name) || seen.has(row.name) || !absolute(row.path) ||
            typeof row.directory_available !== 'boolean' || typeof row.status !== 'string' ||
            typeof row.temporary_locked !== 'boolean' || !Array.isArray(row.members) ||
            !row.members.every(member => record(member) && typeof member.protected === 'boolean' &&
                typeof member.kept === 'boolean') ||
            (row.containers !== null && !pair(row.containers, 'running', 'total')) ||
            !pair(row.tasks, 'running', 'unresolved'))
            throw new Error('Invalid or ambiguous Dwork workspace inventory.');
        seen.add(row.name);
        return {
            name: row.name,
            path: row.path,
            directory_available: row.directory_available,
            status: row.status,
            protected: row.temporary_locked || row.members.some(member => member.protected || member.kept),
            containers: row.containers === null ? null : {
                running: row.containers.running, total: row.containers.total,
            },
            tasks: {running: row.tasks.running, unresolved: row.tasks.unresolved},
            hosts: row.host_services === undefined ? null : hostCounts(row.host_services),
        };
    });
    return {
        workspaces: workspaces.sort((a, b) => a.name.localeCompare(b.name)),
        docker_error: typeof snapshot.docker.error === 'string' ? snapshot.docker.error.slice(0, MAX_ERROR) : null,
    };
}

export function registeredRow(inventory, name, path) {
    if (!validName(name) || !absolute(path))
        throw new Error('Invalid workspace identity.');
    const row = inventory.workspaces.find(entry => entry.name === name);
    if (!row || row.path !== path)
        throw new Error('Workspace registration changed. Refresh the Dwork menu and retry.');
    return row;
}

export function lifecycleArgs(action, name) {
    if (!['up', 'switch', 'down'].includes(action) || !validName(name))
        throw new Error('Invalid named workspace command.');
    return action === 'down' ? [action, name] : [action, name, '--confirm-plan'];
}

export function terminalArgv(find, command) {
    for (const [program, options] of [
        ['xdg-terminal-exec', ['--']],
        ['ptyxis', ['--']],
        ['gnome-terminal', ['--window', '--']],
        ['kgx', ['-e']],
    ]) {
        const path = find(program);
        if (path)
            return [path, ...options, ...command];
    }
    throw new Error('Install xdg-terminal-exec, Ptyxis, GNOME Terminal, or GNOME Console.');
}
