#!@GJS@ -m
// SPDX-License-Identifier: GPL-2.0-or-later
// Standalone GJS helper: keep CLI parsing and subprocesses away from GNOME Shell.
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import System from 'system';
import {parseInventory, registeredRow, lifecycleArgs, terminalArgv, MAX_OUTPUT} from './contract.js';

const MAX_ERROR = 4096;
const script = Gio.File.new_for_uri(import.meta.url).get_path();
let active = null;
let cancelled = false;

function paths() {
    return [...new Set([
        ...(GLib.getenv('PATH') ?? '').split(':').filter(part => GLib.path_is_absolute(part)),
        GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin']),
        '/usr/local/bin', '/usr/bin', '/bin',
    ])];
}

function executable(path) {
    return GLib.file_test(path, GLib.FileTest.IS_REGULAR) &&
        GLib.file_test(path, GLib.FileTest.IS_EXECUTABLE);
}

function find(program) {
    for (const dir of paths()) {
        const path = GLib.build_filenamev([dir, program]);
        if (executable(path))
            return path;
    }
    return null;
}

function launcher(flags) {
    const instance = new Gio.SubprocessLauncher({flags});
    instance.set_cwd(GLib.get_home_dir());
    instance.unsetenv('DWORK_FRONTEND_DIR');
    instance.setenv('PATH', paths().join(':'), true);
    instance.setenv('NO_COLOR', '1', true);
    instance.setenv('PYTHONUNBUFFERED', '1', true);
    return instance;
}

function spawn(instance, argv) {
    if (cancelled) {
        instance.close();
        throw new Error('Dwork request cancelled.');
    }
    try {
        return instance.spawnv(argv);
    } finally {
        instance.close();
    }
}

function wait(process) {
    return new Promise((resolve, reject) => process.wait_async(null, (source, result) => {
        try {
            source.wait_finish(result);
            resolve();
        } catch (error) {
            reject(error);
        }
    }));
}

function readBounded(path, limit, truncate = false) {
    const file = Gio.File.new_for_path(path);
    const size = file.query_info('standard::size', Gio.FileQueryInfoFlags.NONE, null).get_size();
    if (size > limit && !truncate)
        throw new Error('Dwork inventory exceeds the supported output limit.');
    const stream = file.read(null);
    try {
        const data = new Uint8Array(Math.min(size, limit));
        let offset = 0;
        while (offset < data.length) {
            const chunk = stream.read_bytes(Math.min(65536, data.length - offset), null).get_data();
            if (chunk.length === 0)
                break;
            data.set(chunk, offset);
            offset += chunk.length;
        }
        return new TextDecoder().decode(data.subarray(0, offset));
    } finally {
        stream.close(null);
    }
}

async function capture(argv, timeout) {
    // Private temp files avoid buffering an unbounded subprocess response in
    // GNOME Shell; only the normalized bounded result is returned to the panel.
    const root = GLib.dir_make_tmp('dwork-gnome-XXXXXX');
    const out = GLib.build_filenamev([root, 'stdout']);
    const err = GLib.build_filenamev([root, 'stderr']);
    let timer = 0;
    let timedOut = false;
    try {
        const instance = launcher(Gio.SubprocessFlags.NONE);
        instance.set_stdout_file_path(out);
        instance.set_stderr_file_path(err);
        const process = spawn(instance, argv);
        active = process;
        timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, timeout, () => {
            timer = 0;
            timedOut = true;
            process.force_exit();
            return GLib.SOURCE_REMOVE;
        });
        await wait(process);
        if (cancelled || timedOut)
            throw new Error(cancelled ? 'Dwork request cancelled.' : 'Dwork command timed out.');
        if (!process.get_successful()) {
            const diagnostic = readBounded(err, MAX_ERROR, true).trim();
            throw new Error(diagnostic || 'Dwork command failed.');
        }
        return readBounded(out, MAX_OUTPUT);
    } finally {
        active = null;
        if (timer)
            GLib.Source.remove(timer);
        GLib.unlink(out);
        GLib.unlink(err);
        GLib.rmdir(root);
    }
}

async function resolveDwork(preference) {
    let explicit = preference.trim();
    if (explicit.startsWith('~/'))
        explicit = GLib.build_filenamev([GLib.get_home_dir(), explicit.slice(2)]);
    if (explicit && !GLib.path_is_absolute(explicit))
        throw new Error('Set Dwork Executable to an absolute path in Preferences.');
    const candidates = explicit ? [explicit] : [
        GLib.build_filenamev([GLib.get_home_dir(), '.local', 'bin', 'dwork']),
        '/usr/local/bin/dwork',
        ...paths().map(dir => GLib.build_filenamev([dir, 'dwork'])),
    ];
    for (const candidate of new Set(candidates)) {
        if (!executable(candidate))
            continue;
        const version = /^dwork\s+(\d+)\.(\d+)\.(\d+)\s*$/.exec(await capture([candidate, '--version'], 5000));
        if (!version || (Number(version[1]) === 0 && Number(version[2]) < 7))
            throw new Error('Dwork 0.7.0 or newer is required.');
        return candidate;
    }
    throw new Error('Dwork executable not found. Install Dwork or set its path in Preferences.');
}

async function inventory(dwork) {
    return parseInventory(await capture([dwork, 'list', '--json'], 30000));
}

function tty() {
    // This helper runs on Linux. Graphical terminals provide a /dev/pts or
    // /dev/tty device on stdin/stdout; a background pipe or /dev/null is never
    // accepted for lifecycle actions.
    try {
        return [0, 1].every(fd => /^\/dev\/(pts\/\d+|tty\d*)$/.test(GLib.file_read_link('/proc/self/fd/' + fd)));
    } catch (_error) {
        return false;
    }
}

async function launchTerminal(dwork, action, name, path) {
    lifecycleArgs(action, name);
    const gjs = find('gjs');
    if (!gjs)
        throw new Error('GJS is required to open the Dwork terminal.');
    const command = [gjs, '-m', script, 'run', '--executable=' + dwork, action, name, path];
    const process = spawn(launcher(Gio.SubprocessFlags.STDOUT_SILENCE | Gio.SubprocessFlags.STDERR_SILENCE),
        terminalArgv(find, command));
    // A terminal may return before its window exits; never time out or kill
    // a terminal the user has chosen to launch. Check immediate launch errors.
    let timer = 0;
    try {
        const exited = await Promise.race([
            wait(process).then(() => true),
            new Promise(resolve => {
                timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 300, () => {
                    timer = 0;
                    resolve(false);
                    return GLib.SOURCE_REMOVE;
                });
            }),
        ]);
        if (exited && !process.get_successful())
            throw new Error('Terminal launcher failed.');
    } finally {
        if (timer)
            GLib.Source.remove(timer);
    }
}

async function runInteractive(dwork, action, name, path) {
    if (!tty())
        throw new Error('Dwork lifecycle actions require a real interactive terminal.');
    const row = registeredRow(await inventory(dwork), name, path);
    if (action !== 'down' && !row.directory_available)
        throw new Error('Workspace directory unavailable.');
    print(`Dwork: ${name} — review the CLI output and answer each prompt in this terminal.`);
    const process = spawn(launcher(Gio.SubprocessFlags.STDIN_INHERIT), [dwork, ...lifecycleArgs(action, name)]);
    // stdout/stderr inherit the terminal by default.
    await wait(process);
    return process.get_if_exited() ? process.get_exit_status() : 1;
}

function pauseTerminal() {
    print('\nCheck the workspace status after returning to the Dwork menu. Press Enter to close.');
    try {
        const input = Gio.File.new_for_path('/proc/self/fd/0').read(null);
        const line = new Gio.DataInputStream({base_stream: input});
        try {
            line.read_line_utf8(null);
        } finally {
            line.close(null);
        }
    } catch (_error) {
        // Window already closed; no more work is dispatched.
    }
}

async function main(args) {
    const [mode, option, ...values] = args;
    if (!['list', 'folder', 'launch', 'run'].includes(mode) || !option?.startsWith('--executable=') ||
        values.length !== ({list: 0, folder: 2, launch: 3, run: 3})[mode])
        throw new Error('Invalid Dwork helper arguments.');
    if (mode === 'run' && !tty())
        throw new Error('Dwork lifecycle actions require a real interactive terminal.');
    const dwork = await resolveDwork(option.slice('--executable='.length));
    if (mode === 'list') {
        const json = JSON.stringify({...await inventory(dwork), executable: dwork});
        if (new TextEncoder().encode(json).length > MAX_OUTPUT)
            throw new Error('Dwork inventory exceeds the supported output limit.');
        print(json);
    } else if (mode === 'folder') {
        const [name, path] = values;
        const row = registeredRow(await inventory(dwork), name, path);
        if (!row.directory_available || !GLib.file_test(path, GLib.FileTest.IS_DIR))
            throw new Error('Workspace directory unavailable.');
        print(JSON.stringify(path));
    } else {
        const [action, name, path] = values;
        lifecycleArgs(action, name);
        if (mode === 'launch') {
            const row = registeredRow(await inventory(dwork), name, path);
            if (action !== 'down' && !row.directory_available)
                throw new Error('Workspace directory unavailable.');
            await launchTerminal(dwork, action, name, path);
        } else {
            return runInteractive(dwork, action, name, path);
        }
    }
    return 0;
}

let code = 1;
// GLib 2.84 moved Unix-only functions to GLibUnix. Older GNOME versions
// expose the same source in GLib, so choose the available public API.
let addUnixSignal = (...args) => GLib.unix_signal_add(...args);
try {
    const {default: GLibUnix} = await import('gi://GLibUnix');
    if (GLibUnix.signal_add_full)
        addUnixSignal = (...args) => GLibUnix.signal_add_full(...args);
} catch (_error) {
    // Older GNOME / GLib.
}
const signalSource = addUnixSignal(GLib.PRIORITY_DEFAULT, 15, () => {
    cancelled = true;
    active?.force_exit();
    return GLib.SOURCE_CONTINUE;
});
try {
    code = await main(ARGV);
} catch (error) {
    printerr('Dwork: ' + String(error.message ?? error).slice(0, MAX_ERROR));
} finally {
    GLib.Source.remove(signalSource);
    if (ARGV[0] === 'run' && tty())
        pauseTerminal();
}
System.exit(code);
