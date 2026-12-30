'use strict';

const vscode = require('vscode');
const path = require('node:path');
const fs = require('node:fs/promises');
const client = require('./client');

const ACTIONS = [
    { label: 'Switch', value: 'switch', detail: 'Start this workspace and stop eligible outgoing workloads.' },
    { label: 'Start', value: 'up', detail: 'Start this workspace and leave other workspaces running.' },
    { label: 'Stop', value: 'down', detail: 'Stop eligible workloads owned by this workspace.' },
];

function describe(row) {
    const status = {
        host_only: 'Host only', containers: 'Containers',
        directory_unavailable: 'Directory unavailable', docker_unavailable: 'Docker unavailable',
        different_target: 'Different Docker target',
    }[row.status] || row.status;
    const parts = [status];
    if (row.containers) parts.push(row.containers.running + '/' + row.containers.total + ' containers');
    else if (row.status !== 'host_only') parts.push('Container count unknown');
    if (row.tasks.running || row.tasks.unresolved) {
        parts.push(row.tasks.running + ' tasks' + (row.tasks.unresolved ? ', ' + row.tasks.unresolved + ' unresolved' : ''));
    }
    if (row.host_services?.length) {
        parts.push(row.host_services.filter((service) => service.state === 'active').length +
            '/' + row.host_services.length + ' host units active');
    }
    if (row.temporary_locked || row.members.some((member) => member.protected || member.locked || member.kept)) {
        parts.push('Protected');
    }
    return parts.join(' · ');
}

class WorkspaceItem extends vscode.TreeItem {
    constructor(row) {
        super(row.name, vscode.TreeItemCollapsibleState.None);
        this.row = row;
        this.id = row.name;
        this.contextValue = 'dwork.workspace';
        this.description = describe(row);
        this.tooltip = row.path + '\n' + describe(row);
        this.iconPath = new vscode.ThemeIcon(row.directory_available ? 'root-folder' : 'warning');
        this.command = { command: 'dwork.open', title: 'Open Workspace Folder', arguments: [this] };
    }
}

class Controller {
    constructor(context) {
        this.context = context;
        this.emitter = new vscode.EventEmitter();
        this.onDidChangeTreeData = this.emitter.event;
        this.rows = [];
        this.output = vscode.window.createOutputChannel('Dwork');
        this.bar = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 80);
        this.bar.name = 'Dwork Workspaces';
        this.bar.command = 'dwork.switch';
        this.view = vscode.window.createTreeView('dwork.workspaces', { treeDataProvider: this });
        this.refreshing = undefined;
        this.busy = false;
        this.error = undefined;
        this.disposed = false;
        context.subscriptions.push(this, this.emitter, this.output, this.bar, this.view);
        this.updateStatusBar();
        this.bar.show();
    }

    supported() {
        return process.platform !== 'win32' && (!vscode.env.remoteName || vscode.env.remoteName === 'wsl') &&
            vscode.workspace.isTrusted;
    }

    assertSupported() {
        if (!this.supported()) {
            throw new Error('Dwork needs a trusted Linux/macOS or WSL extension host. Native Windows and other remote hosts are not supported.');
        }
    }

    async binary() {
        this.assertSupported();
        // Machine/user setting only: a checked-out .vscode/settings.json must
        // never choose which executable runs host lifecycle operations.
        const inspect = vscode.workspace.getConfiguration('dwork').inspect('executable');
        const configured = inspect?.globalValue ?? '';
        if (typeof configured !== 'string') throw new Error('Invalid user Dwork executable setting.');
        return client.checkedExecutable(configured);
    }

    updateStatusBar() {
        if (this.disposed) return;
        const folders = vscode.workspace.workspaceFolders || [];
        const current = this.rows.find((row) => folders.some((folder) => folder.uri.fsPath === row.path));
        if (this.busy) this.bar.text = '$(sync~spin) Dwork';
        else if (this.error) this.bar.text = '$(warning) Dwork';
        else this.bar.text = current ? '$(folder) Dwork: ' + current.name : '$(folder) Dwork';
        this.bar.tooltip = current && !this.error ? describe(current) + '\nClick to switch workspaces' :
            (this.error || this.rows.length + ' registered workspaces · Click to switch');
    }

    getChildren() {
        if (this.error) {
            const item = new vscode.TreeItem('Dwork unavailable', vscode.TreeItemCollapsibleState.None);
            item.description = this.error.split('\n')[0];
            item.tooltip = this.error;
            item.iconPath = new vscode.ThemeIcon('warning');
            item.command = { command: 'dwork.refresh', title: 'Retry' };
            return [item];
        }
        return this.rows.map((row) => new WorkspaceItem(row));
    }

    getTreeItem(item) { return item; }

    async refresh() {
        if (this.refreshing) return this.refreshing;
        const refresh = async () => {
            try {
                const binary = await this.binary();
                const snapshot = await client.list(binary);
                this.rows = snapshot.workspaces.sort((a, b) => a.name.localeCompare(b.name));
                this.error = undefined;
                if (!this.disposed) this.view.message = this.rows.length + ' registered workspaces';
            } catch (error) {
                this.rows = [];
                this.error = String(error.message || error);
                if (!this.disposed) this.view.message = undefined;
            } finally {
                if (!this.disposed) {
                    this.emitter.fire(undefined);
                    this.updateStatusBar();
                }
            }
        };
        this.refreshing = refresh().finally(() => { this.refreshing = undefined; });
        return this.refreshing;
    }

    async select(item, placeholder) {
        await this.refresh();
        if (this.error) throw new Error(this.error);
        if (item) {
            // Commands can be invoked externally; only accept names and paths
            // from a freshly validated registration snapshot.
            const current = this.rows.find((row) => row.name === item.row?.name && row.path === item.row?.path);
            if (!current) throw new Error('The selected workspace changed. Refresh and select it again.');
            return current;
        }
        if (!this.rows.length) {
            await vscode.window.showInformationMessage('No Dwork workspaces registered. Use the Dwork CLI to register one.');
            return undefined;
        }
        const selected = await vscode.window.showQuickPick(this.rows.map((row) => ({
            label: row.name, description: describe(row), detail: row.path, row,
        })), { placeHolder: placeholder, matchOnDescription: true, matchOnDetail: true });
        return selected?.row;
    }

    async perform(action, item) {
        if (this.busy) {
            await vscode.window.showWarningMessage('A Dwork operation is already in progress.');
            return;
        }
        this.busy = true;
        this.updateStatusBar();
        try {
            const row = await this.select(item, ACTIONS.find((entry) => entry.value === action).label + ' Dwork workspace');
            if (!row) return;
            if (action !== 'down' && !row.directory_available) throw new Error('Workspace directory unavailable.');
            // Recheck identity after the picker, before starting the CLI plan.
            const binary = await this.binary();
            const latest = (await client.list(binary)).workspaces.find((entry) =>
                entry.name === row.name && entry.path === row.path);
            if (!latest) throw new Error('The workspace changed while selecting it.');
            this.output.clear();
            this.output.appendLine('Dwork ' + action + ': ' + row.name + '\n');
            const result = await vscode.window.withProgress({
                location: vscode.ProgressLocation.Notification,
                title: 'Dwork: ' + action + ' ' + row.name,
                cancellable: false,
            }, async () => client.runOperation(binary, action, row.name, {
                output: (text) => { if (!this.disposed) this.output.append(text); },
                confirm: async (prompt, plan) => {
                    if (this.disposed || !this.supported()) return false;
                    this.output.show(true);
                    const summary = ACTIONS.find((entry) => entry.value === action).label +
                        ' workspace ' + row.name + ' (' + row.path + '): ' + prompt;
                    const accepted = plan.length <= 4_000
                        ? await vscode.window.showWarningMessage(summary, {
                            modal: true,
                            detail: plan.trim() + '\n\nDwork rechecks ownership, locks and policy.',
                        }, 'Approve Dwork Plan')
                        : await vscode.window.showWarningMessage(
                            'Dwork: ' + summary + ' Review the complete fresh plan in the Dwork Output panel before approving.',
                            'Approve Dwork Plan',
                        );
                    return accepted === 'Approve Dwork Plan' && !this.disposed && this.supported();
                },
            }));
            await this.refresh();
            if (result.timedOut) {
                this.output.show(true);
                throw new Error('Dwork preflight timed out before requesting consent. Refresh status before retrying.');
            }
            if (result.code !== 0) {
                this.output.show(true);
                throw new Error('Dwork operation failed (' + (result.signal || result.code) + '). See the Dwork Output panel.');
            }
            if (result.declined) {
                await vscode.window.showInformationMessage('Dwork operation finished with confirmation declined or expired. Review the output for any completed actions.');
                return;
            }
            void vscode.window.showInformationMessage('Dwork ' + action + ' completed for ' + row.name + '.');
            if (action === 'switch') {
                const current = this.rows.find((entry) => entry.name === row.name && entry.path === row.path);
                if (!current) throw new Error('Dwork switched, but the folder registration changed; open the folder manually.');
                await this.openFolder(current);
            }
        } catch (error) {
            this.report(error);
        } finally {
            this.busy = false;
            this.updateStatusBar();
        }
    }

    async showPreview(item) {
        if (this.busy) {
            void vscode.window.showWarningMessage('A Dwork operation is already in progress.');
            return;
        }
        this.busy = true;
        this.updateStatusBar();
        try {
            const row = await this.select(item, 'Preview an action for a Dwork workspace');
            if (!row) return;
            const selected = await vscode.window.showQuickPick(ACTIONS, { placeHolder: 'Choose a read-only action preview' });
            if (!selected) return;
            const binary = await this.binary();
            const latest = (await client.list(binary)).workspaces.find((entry) =>
                entry.name === row.name && entry.path === row.path);
            if (!latest) throw new Error('The workspace changed while selecting it.');
            const plan = await client.preview(binary, selected.value, row.name);
            this.output.clear();
            this.output.appendLine('READ-ONLY PREVIEW — Dwork ' + selected.value + ' ' + row.name);
            this.output.append(plan.stdout);
            this.output.append(plan.stderr);
            this.output.show();
        } catch (error) { this.report(error); }
        finally {
            this.busy = false;
            this.updateStatusBar();
        }
    }

    async openFolder(row) {
        this.assertSupported();
        if (!row.directory_available || !(await fs.stat(row.path)).isDirectory()) {
            throw new Error('Workspace directory unavailable.');
        }
        let uri = vscode.Uri.file(row.path);
        const remote = (vscode.workspace.workspaceFolders || []).find((folder) => folder.uri.scheme === 'vscode-remote');
        if (remote) uri = remote.uri.with({ path: row.path });
        // Keep the source editor/window and its unsaved buffers intact.
        await vscode.commands.executeCommand('vscode.openFolder', uri, { forceNewWindow: true });
    }

    async open(item) {
        try {
            const row = await this.select(item, 'Open Dwork workspace folder');
            if (row) await this.openFolder(row);
        } catch (error) { this.report(error); }
    }

    report(error) {
        const message = String(error.message || error);
        this.output.appendLine(message);
        void vscode.window.showErrorMessage(message, 'Show Output').then((selected) => {
            if (selected === 'Show Output' && !this.disposed) this.output.show();
        });
    }

    dispose() { this.disposed = true; }
}

function activate(context) {
    const controller = new Controller(context);
    const register = (name, callback) => context.subscriptions.push(vscode.commands.registerCommand(name, callback));
    register('dwork.refresh', () => controller.refresh());
    register('dwork.switch', (item) => controller.perform('switch', item));
    register('dwork.start', (item) => controller.perform('up', item));
    register('dwork.stop', (item) => controller.perform('down', item));
    register('dwork.preview', (item) => controller.showPreview(item));
    register('dwork.open', (item) => controller.open(item));
    register('dwork.showOutput', () => controller.output.show());
    context.subscriptions.push(
        vscode.workspace.onDidChangeWorkspaceFolders(() => controller.updateStatusBar()),
        vscode.workspace.onDidChangeConfiguration((event) => {
            if (event.affectsConfiguration('dwork.executable') && !controller.busy) void controller.refresh();
        }),
        vscode.window.onDidChangeWindowState((state) => {
            if (state.focused && controller.view.visible && !controller.busy) void controller.refresh();
        }),
        controller.view.onDidChangeVisibility((event) => {
            if (event.visible && !controller.busy) void controller.refresh();
        }),
    );
    void controller.refresh();
}

module.exports = { activate, describe };
