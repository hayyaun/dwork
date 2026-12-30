'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const Module = require('node:module');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const client = require('../src/client');

class EventEmitter {
    constructor() { this.event = () => ({dispose() {}}); }
    fire() {}
    dispose() {}
}

test('extension entrypoint registers sidebar, status bar and user-initiated operations', async (t) => {
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'dwork-vscode-ui-fixture-'));
    t.after(() => fs.rm(dir, {recursive:true, force:true}));
    const row = {
        name: 'fixture', path: dir, status: 'host_only', directory_available: true,
        temporary_locked: false, members: [], containers: null, tasks: {running:0, unresolved:0},
    };
    const calls = new Map(), executed = [], errors = [], observed = [], confirmations = [];
    let provider, bar, mode = 'approve';
    const noopEvent = () => ({dispose() {}});
    const output = {text:'', clear() {this.text='';}, append(value) {this.text+=value;},
        appendLine(value) {this.text+=value+'\n';}, show() {}, dispose() {}};
    const vscode = {
        TreeItem: class { constructor(label) {this.label=label;} },
        TreeItemCollapsibleState: {None:0},
        ThemeIcon: class {},
        StatusBarAlignment: {Left:0},
        ProgressLocation: {Notification:1},
        EventEmitter,
        Uri: {file: (value) => ({fsPath:value})},
        env: {},
        workspace: {
            isTrusted:true, workspaceFolders: [],
            getConfiguration: () => ({inspect: () => ({globalValue:'', workspaceValue:'/untrusted/evil'})}),
            onDidChangeWorkspaceFolders:noopEvent,
            onDidChangeConfiguration:noopEvent,
        },
        window: {
            createOutputChannel: () => output,
            createStatusBarItem: () => bar = {show() {}, dispose() {}},
            createTreeView: (id, opts) => {
                assert.equal(id, 'dwork.workspaces');
                provider=opts.treeDataProvider;
                return {onDidChangeVisibility:noopEvent, dispose() {}};
            },
            onDidChangeWindowState: noopEvent,
            showQuickPick: async (items) => items[0],
            withProgress: async (_options, task) => task(),
            showWarningMessage: async (message, options) => {
                confirmations.push({message, detail:options.detail});
                return mode === 'approve' ? 'Approve Dwork Plan' : undefined;
            },
            showInformationMessage: async () => {},
            showErrorMessage: async (message) => { errors.push(message); },
        },
        commands: {
            registerCommand: (name, fn) => {calls.set(name, fn); return {dispose(){}};},
            executeCommand: async (...args) => { executed.push(args); },
        },
    };
    const oldLoad = Module._load;
    Module._load = function(request, ...args) {
        return request === 'vscode' ? vscode : oldLoad.call(this, request, ...args);
    };
    let extension;
    try { extension = require('../src/extension'); }
    finally { Module._load = oldLoad; }
    t.mock.method(client, 'checkedExecutable', async (configured) => {
        assert.equal(configured, '', 'do not execute a project-scoped binary');
        return '/fixture/dwork';
    });
    t.mock.method(client, 'list', async () => {
        observed.push('list');
        return { workspaces: [row] };
    });
    t.mock.method(client, 'runOperation', async (binary, action, name, handlers) => {
        assert.equal(binary, '/fixture/dwork');
        assert.equal(name, row.name);
        observed.push(action);
        const plan = 'Start exact fixture and stop only owned outgoing workloads.';
        handlers.output(plan);
        const approved = await handlers.confirm('Apply the listed plan?', plan);
        return {code:0, declined:!approved};
    });
    const ctx = {subscriptions:[]};
    extension.activate(ctx);
    await calls.get('dwork.refresh')();
    assert.deepEqual(provider.getChildren().map((item) => item.label), [row.name]);
    assert.match(bar.text, /Dwork/);
    assert.ok(observed.every((value) => value === 'list'), 'startup must be observation only');
    assert.equal(calls.size, 7);
    await calls.get('dwork.switch')();
    assert.equal(executed.length, 1);
    assert.equal(executed[0][0], 'vscode.openFolder');
    assert.equal(executed[0][1].fsPath, dir);
    assert.equal(executed[0][2].forceNewWindow, true);
    assert.match(confirmations[0].detail, /Start exact fixture/);
    mode = 'deny';
    await calls.get('dwork.switch')();
    await calls.get('dwork.start')();
    await calls.get('dwork.stop')();
    assert.equal(executed.length, 1, 'declined operations must not open another editor');
    assert.ok(observed.includes('down'));
    assert.equal(errors.length, 0);
    for (const subscription of ctx.subscriptions) subscription.dispose?.();
});
