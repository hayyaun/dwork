'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const os = require('node:os');
const path = require('node:path');
const client = require('../src/client');

const row = {
    name: 'test.dev', path: '/tmp/test project', status: 'host_only', directory_available: true,
    temporary_locked: false, members: [], containers: null, tasks: { running: 0, unresolved: 0 },
};
const snapshot = { schema_version: 1, scope: 'registered', docker: {}, workspaces: [row] };

async function fixture(t, scenario = 'normal') {
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'dwork-vscode-test-'));
    t.after(() => fs.rm(dir, { recursive: true, force: true }));
    const script = path.join(dir, 'fake dwork');
    await fs.writeFile(script, `#!${process.execPath}
const fs = require('node:fs');
const path = require('node:path');
const sleep = (ms) => new Promise(resolve => setTimeout(resolve, ms));
const args = process.argv.slice(2);
const root = process.env.DWORK_FRONTEND_DIR;
const scenario = ${JSON.stringify(scenario)};
const response = ${JSON.stringify(snapshot)};
function write(name, data) {
    fs.writeFileSync(path.join(root, name + '.tmp'), JSON.stringify(data));
    fs.renameSync(path.join(root, name + '.tmp'), path.join(root, name));
}
function read() {
    try { return JSON.parse(fs.readFileSync(path.join(root, 'reply.json'), 'utf8')); }
    catch { return {}; }
}
async function prompt(i, question) {
    const id = String(i).repeat(32);
    write('prompt.json', {id, prompt: question, pending: true});
    // Deliberately create the prompt file first and delay its stdout marker.
    await sleep(220);
    console.log('Fresh plan: exact workspace test.dev; ' + question);
    if (scenario !== 'missing-marker') {
        console.log(question + ' [waiting for frontend confirmation]');
    }
    const deadline = Date.now() + 1300;
    while (Date.now() < deadline) {
        const answer = read();
        if (answer.id === id && typeof answer.approve === 'boolean') {
            write('prompt.json', {id, prompt: question, pending: false});
            return answer.approve;
        }
        await sleep(50);
    }
    console.log('Frontend confirmation expired; consent declined.');
    write('prompt.json', {id, prompt: question, pending: false});
    return false;
}
(async () => {
    if (args[0] === '--version') { console.log(scenario === 'old' ? 'dwork 0.6.1' : 'dwork 0.7.0'); return; }
    if (args[0] === 'list') {
        if (root) process.exit(44);
        console.log(JSON.stringify(response)); return;
    }
    if (args.includes('--dry-run')) {
        if (root) process.exit(45);
        console.log('Read-only preview'); return;
    }
    if (!root || args[1] !== 'test.dev') process.exit(46);
    if (args[0] !== 'down' && !args.includes('--confirm-plan')) process.exit(47);
    if ((fs.statSync(root).mode & 0o077) !== 0) process.exit(48);
    if (scenario === 'no-prompt') return;
    if (scenario === 'stalled') { await sleep(2500); return; }
    if (scenario === 'error') process.exit(2);
    if (!await prompt(1, 'Apply workspace plan?')) return;
    console.log('Applying the approved plan.');
    if (scenario === 'two-prompts') await prompt(2, 'Launch optional browser?');
})().catch(error => { console.error(error); process.exit(1); });
`, { mode: 0o700 });
    return script;
}

test('snapshot rejects invalid schema, names, duplicates and relative paths', () => {
    assert.equal(client.decodeSnapshot(JSON.stringify(snapshot)).workspaces[0].name, row.name);
    for (const other of [
        { ...snapshot, schema_version: 2 },
        { ...snapshot, workspaces: [{ ...row, name: '--all' }] },
        { ...snapshot, workspaces: [row, row] },
        { ...snapshot, workspaces: [{ ...row, path: 'relative/path' }] },
        { ...snapshot, workspaces: [{ ...row, containers: {running: '1', total: 3} }] },
    ]) assert.throws(() => client.decodeSnapshot(JSON.stringify(other)));
});

test('only fixed, single validated names can become argv', () => {
    assert.deepEqual(client.actionArguments('switch', 'test.dev'), ['switch', 'test.dev', '--confirm-plan']);
    assert.deepEqual(client.actionArguments('down', 'test.dev'), ['down', 'test.dev']);
    for (const name of ['', '--all', 'test;rm', 'name with space', 'a/b']) {
        assert.throws(() => client.actionArguments('up', name));
    }
    assert.throws(() => client.actionArguments('forget', 'test.dev'));
});

test('machine executable path cannot be relative', async () => {
    await assert.rejects(client.executable('./dwork'), /absolute path/);
});

test('version gate, observation and preview never inherit a consent directory', async (t) => {
    const script = await fixture(t);
    const old = await fixture(t, 'old');
    assert.equal(await client.checkedExecutable(script), script);
    await assert.rejects(client.checkedExecutable(old), /0\.7\.0/);
    const previous = process.env.DWORK_FRONTEND_DIR;
    process.env.DWORK_FRONTEND_DIR = '/should/not/be/inherited';
    try {
        assert.deepEqual((await client.list(script)).workspaces, [row]);
        assert.match((await client.preview(script, 'switch', row.name)).stdout, /Read-only/);
    } finally {
        if (previous === undefined) delete process.env.DWORK_FRONTEND_DIR;
        else process.env.DWORK_FRONTEND_DIR = previous;
    }
});

test('prompt reply binds to exact pending ID and requires a boolean', async (t) => {
    const dir = await fs.mkdtemp(path.join(os.tmpdir(), 'dwork-vscode-prompt-test-'));
    t.after(() => fs.rm(dir, { recursive: true, force: true }));
    await fs.writeFile(path.join(dir, 'prompt.json'), JSON.stringify({pending:true, id:'1'.repeat(32), prompt:'Test'}));
    assert.equal(await client.reply(dir, '2'.repeat(32), true), false);
    assert.equal(await client.reply(dir, '1'.repeat(32), 'true'), false);
    assert.equal(await client.reply(dir, '1'.repeat(32), true), true);
    assert.deepEqual(JSON.parse(await fs.readFile(path.join(dir, 'reply.json'))), {id:'1'.repeat(32), approve:true});
});

test('switch shows the complete fresh plan before approving or opening', async (t) => {
    const script = await fixture(t);
    let output = '', confirmations = 0;
    const result = await client.runOperation(script, 'switch', row.name, {
        output: (text) => { output += text; },
        confirm: (prompt, plan) => {
            confirmations += 1;
            assert.equal(prompt, 'Apply workspace plan?');
            assert.match(plan, /Fresh plan: exact workspace test.dev/);
            assert.match(plan, /\[waiting for frontend confirmation\]/);
            return true;
        },
    });
    assert.equal(confirmations, 1);
    assert.equal(result.code, 0);
    assert.equal(result.declined, false);
    assert.match(output, /Applying the approved plan/);
});

test('separate CLI prompts need separate consent and decline blocks auto-open', async (t) => {
    const script = await fixture(t, 'two-prompts');
    let count = 0;
    const result = await client.runOperation(script, 'switch', row.name, {
        output() {},
        confirm: () => ++count === 1,
    });
    assert.equal(count, 2);
    assert.equal(result.code, 0);
    assert.equal(result.declined, true);
});

test('missing marker cannot authorize, exit zero without prompt cannot imply a switch', async (t) => {
    const script = await fixture(t, 'missing-marker');
    const noPrompt = await fixture(t, 'no-prompt');
    let asked = false;
    for (const binary of [script, noPrompt]) {
        const result = await client.runOperation(binary, 'switch', row.name, {
            output() {},
            confirm() { asked = true; return true; },
        });
        assert.equal(result.code, 0);
        assert.equal(result.declined, true);
    }
    assert.equal(asked, false);
});

test('denial and CLI failures are not reported as switch success', async (t) => {
    const script = await fixture(t);
    const failed = await fixture(t, 'error');
    const handlers = { output() {}, confirm: () => false };
    assert.deepEqual((await client.runOperation(script, 'switch', row.name, handlers)).declined, true);
    const result = await client.runOperation(failed, 'switch', row.name, handlers);
    assert.equal(result.code, 2);
    assert.equal(result.declined, true);
});

test('CLI can exit while the confirmation UI is outstanding', async (t) => {
    const script = await fixture(t);
    const start = Date.now();
    const result = await client.runOperation(script, 'switch', row.name, {
        output() {},
        confirm: () => new Promise(() => {}), // UI never returns
    });
    assert.equal(result.code, 0);
    assert.equal(result.declined, true);
    assert.ok(Date.now() - start < 4_000);
});

test('a stalled preflight is interrupted before any consent or mutation', async (t) => {
    const script = await fixture(t, 'stalled');
    let asked = false;
    const result = await client.runOperation(script, 'switch', row.name, {
        output() {},
        confirm() { asked = true; return true; },
        preflightTimeoutMs: 200,
    });
    assert.equal(result.timedOut, true);
    assert.equal(result.declined, true);
    assert.equal(asked, false);
});
