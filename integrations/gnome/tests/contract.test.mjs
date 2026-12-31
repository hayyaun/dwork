// SPDX-License-Identifier: GPL-2.0-or-later
import {test} from 'node:test';
import assert from 'node:assert/strict';
import {parseInventory, registeredRow, lifecycleArgs, terminalArgv} from '../contract.js';

function snapshot() {
    return {
        schema_version: 1, scope: 'registered', docker: {error: 'not connected'},
        workspaces: [{
            name: 'Atlas', path: '/tmp/project name', directory_available: true,
            status: 'future_status', temporary_locked: false,
            members: [{protected: false, kept: true}],
            containers: null, tasks: {running: 0, unresolved: 1},
            host_services: [
                {name: 'api', driver: 'systemd-user', unit: 'api.service', state: 'active'},
                {name: 'web', driver: 'systemd-user', unit: 'web.service', state: 'unavailable'},
            ],
        }],
    };
}

test('unknown inventory fields and protection survive; no invented counts', () => {
    const result = parseInventory(JSON.stringify(snapshot()));
    const row = result.workspaces[0];
    assert.equal(row.containers, null);
    assert.equal(row.status, 'future_status');
    assert.equal(row.protected, true);
    assert.deepEqual(row.hosts, {active: 1, total: 2, unknown: 1});
    assert.equal(row.tasks.unresolved, 1);
});

test('malformed or ambiguous inventory fails closed', () => {
    const invalid = [
        data => { data.schema_version = 2; },
        data => { data.scope = 'current'; },
        data => data.workspaces.push(data.workspaces[0]),
        data => { data.workspaces[0].name = '--group'; },
        data => { data.workspaces[0].name = 'Atlas\n'; },
        data => { data.workspaces[0].path = '../project'; },
        data => { data.workspaces[0].containers = {running: true, total: 2}; },
        data => { data.workspaces[0].host_services = 'unknown'; },
        data => { delete data.workspaces[0].containers; },
    ];
    for (const change of invalid) {
        const data = snapshot();
        change(data);
        assert.throws(() => parseInventory(JSON.stringify(data)));
    }
});

test('changed registration never resolves a different path', () => {
    const state = parseInventory(JSON.stringify(snapshot()));
    assert.equal(registeredRow(state, 'Atlas', '/tmp/project name').name, 'Atlas');
    assert.throws(() => registeredRow(state, 'Atlas', '/tmp/other'));
});

test('activation always requires a fresh review and terminal gets literal argv', () => {
    assert.deepEqual(lifecycleArgs('up', 'Atlas'), ['up', 'Atlas', '--confirm-plan']);
    assert.deepEqual(lifecycleArgs('switch', 'Atlas'), ['switch', 'Atlas', '--confirm-plan']);
    assert.deepEqual(lifecycleArgs('down', 'Atlas'), ['down', 'Atlas']);
    for (const [action, name] of [['delete', 'Atlas'], ['up', '--group'], ['up', 'a;ls']])
        assert.throws(() => lifecycleArgs(action, name));
    const command = ['/usr/bin/gjs', '-m', '/tmp/script path.js', '/tmp/project name; echo no'];
    assert.deepEqual(terminalArgv(() => '/usr/bin/xdg-terminal-exec', command),
        ['/usr/bin/xdg-terminal-exec', '--', ...command]);
    assert.throws(() => terminalArgv(() => null, command));
});
