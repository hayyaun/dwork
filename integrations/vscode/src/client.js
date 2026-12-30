'use strict';

const { spawn } = require('node:child_process');
const fs = require('node:fs/promises');
const { constants } = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { setTimeout: delay } = require('node:timers/promises');

const NAME = /^[A-Za-z0-9][A-Za-z0-9_.-]*$/;
const ID = /^[a-f0-9]{32}$/;
const MAX_OUTPUT = 2 * 1024 * 1024;

function environment(session) {
    const env = { ...process.env, NO_COLOR: '1', PYTHONUNBUFFERED: '1' };
    delete env.DWORK_FRONTEND_DIR;
    if (session) env.DWORK_FRONTEND_DIR = session;
    return env;
}

async function executable(configured = '') {
    if (configured && !path.isAbsolute(configured)) {
        throw new Error('Dwork executable must be an absolute path in your user settings.');
    }
    const candidates = configured ? [configured] : [
        ...((process.env.PATH || '').split(path.delimiter).filter((entry) => path.isAbsolute(entry)).map((entry) => path.join(entry, 'dwork'))),
        path.join(os.homedir(), '.local', 'bin', 'dwork'),
    ];
    for (const candidate of candidates) {
        try {
            await fs.access(candidate, constants.X_OK);
            if ((await fs.stat(candidate)).isFile()) return candidate;
        } catch { /* try next absolute executable */ }
    }
    throw new Error('Dwork executable unavailable. Install Dwork 0.7.0 or newer, or set dwork.executable.');
}

async function collect(binary, args, timeout = 20_000, cwd = os.homedir()) {
    return new Promise((resolve, reject) => {
        let stdout = [], stderr = [], bytes = 0, finished = false;
        const child = spawn(binary, args, { cwd, env: environment(), shell: false, stdio: ['ignore', 'pipe', 'pipe'] });
        const finish = (error, value) => {
            if (finished) return;
            finished = true;
            clearTimeout(timer);
            if (error) reject(error); else resolve(value);
        };
        const timer = setTimeout(() => {
            child.kill('SIGKILL');
            finish(new Error('Dwork observation timed out.'));
        }, timeout);
        function append(chunks, chunk) {
            bytes += chunk.length;
            if (bytes > MAX_OUTPUT) {
                child.kill('SIGKILL');
                finish(new Error('Dwork response exceeded the observation size limit.'));
                return;
            }
            chunks.push(chunk);
        }
        child.stdout.on('data', (data) => append(stdout, data));
        child.stderr.on('data', (data) => append(stderr, data));
        child.on('error', (error) => finish(error));
        child.on('close', (code) => {
            const output = Buffer.concat(stdout).toString('utf8');
            const diagnostic = Buffer.concat(stderr).toString('utf8');
            if (code !== 0) finish(new Error(diagnostic.trim() || output.trim() || 'Dwork exited unsuccessfully.'));
            else finish(null, { stdout: output, stderr: diagnostic });
        });
    });
}

async function checkedExecutable(configured) {
    const binary = await executable(configured);
    const result = await collect(binary, ['--version'], 5_000);
    const match = /^dwork\s+(\d+)\.(\d+)\.(\d+)$/.exec(result.stdout.trim());
    if (!match || Number(match[1]) === 0 && Number(match[2]) < 7) {
        throw new Error('Dwork Workspaces requires Dwork 0.7.0 or newer.');
    }
    return binary;
}

function isCount(value) {
    return Number.isSafeInteger(value) && value >= 0;
}

function decodeSnapshot(text) {
    const value = JSON.parse(text);
    if (!value || value.schema_version !== 1 || value.scope !== 'registered' ||
        !value.docker || !Array.isArray(value.workspaces)) {
        throw new Error('Unsupported Dwork status schema.');
    }
    const names = new Set();
    for (const row of value.workspaces) {
        if (!row || typeof row.name !== 'string' || !NAME.test(row.name) || names.has(row.name) ||
            typeof row.path !== 'string' || !path.isAbsolute(row.path) || row.path.includes('\0') ||
            typeof row.directory_available !== 'boolean' || typeof row.status !== 'string' ||
            typeof row.temporary_locked !== 'boolean' || !Array.isArray(row.members) ||
            !row.members.every((member) => member && typeof member.locked === 'boolean' &&
                typeof member.protected === 'boolean' && typeof member.kept === 'boolean') ||
            !(row.containers === null || (row.containers && isCount(row.containers.running) &&
                isCount(row.containers.total))) || !row.tasks || !isCount(row.tasks.running) ||
            !isCount(row.tasks.unresolved) ||
            (row.host_services !== undefined && (!Array.isArray(row.host_services) ||
                !row.host_services.every((service) => service && typeof service.state === 'string')))) {
            throw new Error('Invalid Dwork workspace snapshot.');
        }
        names.add(row.name);
    }
    return value;
}

function actionArguments(action, name) {
    if (typeof name !== 'string' || !NAME.test(name) || !['up', 'switch', 'down'].includes(action)) {
        throw new Error('Invalid Dwork workspace action.');
    }
    return [action, name, ...(action !== 'down' ? ['--confirm-plan'] : [])];
}

async function list(binary) {
    const result = await collect(binary, ['list', '--json']);
    return decodeSnapshot(result.stdout);
}

async function preview(binary, action, name) {
    return collect(binary, [...actionArguments(action, name), '--dry-run']);
}

async function readPrompt(session) {
    try {
        const value = JSON.parse(await fs.readFile(path.join(session, 'prompt.json'), 'utf8'));
        if (value && value.pending === true && typeof value.id === 'string' && ID.test(value.id) &&
            typeof value.prompt === 'string' && value.prompt.length <= 16_000) {
            return value;
        }
    } catch { /* the CLI may not have opened a prompt yet */ }
    return undefined;
}

async function reply(session, token, approve) {
    if (!ID.test(token) || typeof approve !== 'boolean') return false;
    const pending = await readPrompt(session);
    if (!pending || pending.id !== token) return false;
    const tmp = path.join(session, 'reply.' + token + '.tmp');
    await fs.writeFile(tmp, JSON.stringify({ id: token, approve }), { mode: 0o600, flag: 'wx' });
    await fs.rename(tmp, path.join(session, 'reply.json'));
    return true;
}

/**
 * Transport fresh CLI confirmations only; never attempt to implement Dwork's
 * ownership or lifecycle policy. The process owns the operation after consent.
 * Ctrl+C/timeout is deliberately not applied to an already-running mutation.
 */
async function runOperation(binary, action, name, handlers) {
    const args = actionArguments(action, name);
    const session = await fs.mkdtemp(path.join(os.tmpdir(), 'dwork-vscode-'));
    let result, closed;
    try {
        await fs.chmod(session, 0o700);
        const child = spawn(binary, args, {
            cwd: os.homedir(), env: environment(session), shell: false, stdio: ['ignore', 'pipe', 'pipe'],
        });
        let latestOutput = '', expired = false;
        let promptOutput = '', omittedOutput = false, stdoutLine = '';
        const markers = [];
        const receive = (chunk, stream) => {
            const text = chunk.toString('utf8');
            latestOutput = (latestOutput + text).slice(-4096);
            promptOutput += text;
            if (promptOutput.length > MAX_OUTPUT) {
                omittedOutput = true;
                promptOutput = promptOutput.slice(-MAX_OUTPUT);
            }
            if (latestOutput.includes('Frontend confirmation expired; consent declined.')) expired = true;
            if (stream === 'stdout') {
                // The CLI writes prompt.json before flushing this exact stdout
                // line. Do not present consent before receiving the line; this
                // means all earlier stdout plan lines have arrived.
                stdoutLine += text;
                const lines = stdoutLine.split('\n');
                stdoutLine = lines.pop().slice(-20_000);
                for (const line of lines) {
                    const suffix = ' [waiting for frontend confirmation]';
                    if (line.endsWith(suffix)) markers.push(line.slice(0, -suffix.length));
                }
            }
            handlers.output(text);
        };
        child.stdout.setEncoding('utf8');
        child.stderr.setEncoding('utf8');
        child.stdout.on('data', (text) => receive(text, 'stdout'));
        child.stderr.on('data', (text) => receive(text, 'stderr'));
        closed = new Promise((resolve) => {
            child.on('error', (error) => { result = { code: null, error }; resolve(); });
            child.on('close', (code, signal) => {
                if (!result) result = { code, signal };
                resolve();
            });
        });
        const answered = new Set();
        let approvedAny = false, declined = false, timedOut = false;
        const preflightDeadline = performance.now() + (handlers.preflightTimeoutMs ?? 60_000);
        while (!result) {
            const prompt = await readPrompt(session);
            if (!result && answered.size === 0 && !prompt && performance.now() >= preflightDeadline) {
                // No human consent has been requested or supplied. Only the
                // preflight can be interrupted, never an approved operation.
                timedOut = true;
                child.kill('SIGINT');
                await Promise.race([delay(2_000), closed]);
                if (!result) child.kill('SIGKILL');
                await closed;
                break;
            }
            if (!result && prompt && !answered.has(prompt.id) && markers.includes(prompt.prompt)) {
                markers.splice(0, markers.indexOf(prompt.prompt) + 1);
                answered.add(prompt.id);
                // Give an already-written stderr warning its own delivery turn.
                // Recheck identity before asking after the stream drain.
                await Promise.race([delay(75), closed]);
                if (result || (await readPrompt(session))?.id !== prompt.id) {
                    declined = true;
                    continue;
                }
                if (omittedOutput || !promptOutput.trim()) {
                    declined = true;
                    await reply(session, prompt.id, false);
                    handlers.output('\nDwork extension declined confirmation: plan output is incomplete or too large. Review in the CLI.\n');
                    continue;
                }
                // Approval UI can outlive a closed CLI. Discard its result on exit
                // instead of blocking completion or authorizing a later prompt.
                const answer = await Promise.race([
                    Promise.resolve().then(() => handlers.confirm(prompt.prompt, promptOutput)).then(
                        (value) => ({ approve: value === true }), () => ({ approve: false }),
                    ),
                    closed.then(() => ({ closed: true })),
                ]);
                if (answer.closed || result) {
                    declined = true;
                    break;
                }
                const accepted = await reply(session, prompt.id, answer.approve);
                if (accepted && answer.approve) approvedAny = true;
                else declined = true;
            }
            if (!result) await Promise.race([delay(150), closed]);
        }
        await closed;
        if (result.error) throw result.error;
        return {
            code: result.code,
            signal: result.signal,
            declined: declined || expired || timedOut || (action !== 'down' && !approvedAny),
            timedOut,
        };
    } finally {
        // If a filesystem/UI error occurs mid-operation, the CLI's consent
        // timeout denies outstanding prompts. Wait for CLI ownership to end.
        if (closed && !result) await closed;
        await fs.rm(session, { recursive: true, force: true });
    }
}

module.exports = {
    environment, executable, checkedExecutable, collect, decodeSnapshot,
    actionArguments, list, preview, readPrompt, reply, runOperation,
};
