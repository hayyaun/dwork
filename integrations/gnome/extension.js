// SPDX-License-Identifier: GPL-2.0-or-later
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import Pango from 'gi://Pango';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const STATUS_LABELS = {
    host_only: 'Host only',
    containers: 'Containers',
    directory_unavailable: 'Folder unavailable',
    docker_unavailable: 'Docker unavailable',
    different_target: 'Different Docker target',
};

const PAGE_SIZE = 12;

function plainText(value, limit = 240) {
    // St labels display literal text. Remove control characters so a workspace
    // can't insert misleading newlines or terminal escape sequences into a menu.
    return String(value).replace(/[\u0000-\u001f\u007f-\u009f\u202a-\u202e\u2066-\u2069]/g, ' ').slice(0, limit);
}

function details(row) {
    const parts = [STATUS_LABELS[row.status] ?? plainText(row.status, 80)];
    parts.push(row.containers ? `${row.containers.running}/${row.containers.total} containers` : 'Containers unknown');
    if (row.hosts?.total) {
        const unknown = row.hosts.unknown ? ` (${row.hosts.unknown} unknown)` : '';
        parts.push(`${row.hosts.active}/${row.hosts.total} active hosts${unknown}`);
    }
    parts.push(`${row.tasks.running} tasks`);
    if (row.tasks.unresolved)
        parts.push(`${row.tasks.unresolved} unresolved`);
    if (row.protected)
        parts.push('Protected');
    return parts.join(' · ');
}

// The menu tends to be opened repeatedly. Run only on demand, cancel stale
// read-only queries, and never start a persistent poller inside GNOME Shell.
export default class DworkExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._indicator = new PanelMenu.Button(0.0, 'Dwork Workspaces', false);
        this._indicator.add_child(new St.Icon({
            gicon: Gio.FileIcon.new(Gio.File.new_for_path(
                GLib.build_filenamev([this.path, 'icons', 'dwork-symbolic.svg']))),
            style_class: 'system-status-icon',
        }));
        this._requests = new Set();
        this._generation = 0;
        this._rows = [];
        this._executable = null;
        this._page = 0;
        this._busy = false;
        this._menuError = null;

        const menu = this._indicator.menu;
        const searchItem = new PopupMenu.PopupBaseMenuItem({
            reactive: false, activate: false, can_focus: false,
        });
        this._search = new St.Entry({
            hint_text: 'Find a Dwork workspace…', can_focus: true,
            track_hover: true, x_expand: true,
            accessible_name: 'Search registered Dwork workspaces',
        });
        searchItem.add_child(this._search);
        menu.addMenuItem(searchItem);
        this._searchSignal = this._search.clutter_text.connect('text-changed', () => {
            this._page = 0;
            this._render();
        });

        this._section = new PopupMenu.PopupMenuSection();
        menu.addMenuItem(this._section);
        menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());
        const refresh = new PopupMenu.PopupMenuItem('Refresh workspaces');
        refresh.connect('activate', () => void this._refresh());
        menu.addMenuItem(refresh);
        menu.addAction('Dwork preferences', () => this.openPreferences());
        this._openSignal = menu.connect('open-state-changed', (_menu, opened) => {
            if (opened)
                void this._refresh();
        });
        this._settingsSignal = this._settings.connect('changed::executable', () => {
            void this._refresh();
        });

        Main.panel.addToStatusArea(this.uuid, this._indicator);
        this._render();
    }

    disable() {
        // These subprocesses are helpers that read inventory or dispatch the
        // terminal. Stop any preflight still running, without signalling a
        // separately launched interactive terminal.
        for (const request of this._requests ?? []) {
            request.cancellable.cancel();
            try { request.process.send_signal(15); } catch (_error) { /* already exited */ }
        }
        this._requests?.clear();
        if (this._settingsSignal)
            this._settings.disconnect(this._settingsSignal);
        if (this._searchSignal)
            this._search.clutter_text.disconnect(this._searchSignal);
        if (this._openSignal)
            this._indicator.menu.disconnect(this._openSignal);
        this._indicator?.destroy();
        this._settings = null;
        this._settingsSignal = null;
        this._search = null;
        this._searchSignal = null;
        this._section = null;
        this._openSignal = null;
        this._indicator = null;
        this._rows = [];
        this._executable = null;
        this._menuError = null;
        this._requests = null;
        this._activeRefresh = null;
    }

    async _helper(args) {
        const gjs = GLib.find_program_in_path('gjs');
        if (!gjs || !GLib.path_is_absolute(gjs))
            throw new Error('GJS executable unavailable.');
        const launcher = new Gio.SubprocessLauncher({
            flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE,
        });
        launcher.set_cwd(GLib.get_home_dir());
        launcher.unsetenv('DWORK_FRONTEND_DIR');
        const helper = GLib.build_filenamev([this.path, 'dwork_client.js']);
        let process;
        try {
            process = launcher.spawnv([gjs, '-m', helper, ...args]);
        } finally {
            launcher.close();
        }
        const requests = this._requests;
        const request = {process, cancellable: new Gio.Cancellable()};
        requests.add(request);
        if (args[0] === 'list')
            this._activeRefresh = request;
        try {
            // Callback form works on all targeted GNOME Shell ESModule versions.
            const [out, err] = await new Promise((resolve, reject) => {
                process.communicate_utf8_async(null, request.cancellable, (source, result) => {
                    try {
                        const [, stdout, stderr] = source.communicate_utf8_finish(result);
                        resolve([stdout, stderr]);
                    } catch (error) {
                        reject(error);
                    }
                });
            });
            if (!process.get_successful())
                throw new Error(plainText(err || 'Dwork command failed.', 400));
            return out;
        } finally {
            requests.delete(request);
            if (this._activeRefresh === request)
                this._activeRefresh = null;
        }
    }

    async _refresh() {
        if (!this._indicator)
            return;
        // An old promise can settle after the extension is disabled/re-enabled.
        // Use the request-set identity as a session token as well as generation.
        const session = this._requests;
        const generation = ++this._generation;
        if (this._activeRefresh) {
            this._activeRefresh.cancellable.cancel();
            try { this._activeRefresh.process.send_signal(15); } catch (_error) { /* already exited */ }
            this._activeRefresh = null;
        }
        this._busy = true;
        this._menuError = null;
        this._rows = [];
        this._executable = null;
        this._render();
        const current = () => this._requests === session && this._generation === generation;
        try {
            const output = await this._helper([
                'list', '--executable=' + this._settings.get_string('executable'),
            ]);
            if (!current())
                return;
            const snapshot = JSON.parse(output);
            this._rows = snapshot.workspaces;
            this._executable = snapshot.executable;
            this._menuError = snapshot.docker_error;
        } catch (error) {
            if (current())
                this._menuError = error.message;
        } finally {
            if (current()) {
                this._busy = false;
                this._page = 0;
                this._render();
            }
        }
    }

    _note(text) {
        this._section.addMenuItem(this._infoRow(text));
    }

    _infoRow(text) {
        const item = new PopupMenu.PopupMenuItem(plainText(text, 400), {
            reactive: false, can_focus: false,
        });
        item.label.add_style_class_name('dwork-info-label');
        item.label.clutter_text.line_wrap = true;
        item.label.clutter_text.line_wrap_mode = Pango.WrapMode.WORD_CHAR;
        item.label.clutter_text.ellipsize = Pango.EllipsizeMode.NONE;
        return item;
    }

    _render() {
        if (!this._indicator)
            return;
        this._section.removeAll();
        if (this._busy) {
            this._note('Reading Dwork workspace status…');
            return;
        }
        if (this._menuError)
            this._note(this._menuError);
        if (!this._executable) {
            if (!this._menuError)
                this._note('Open this menu to load registered workspaces.');
            return;
        }
        if (this._rows.length === 0) {
            this._note('No registered workspaces. Register a project with Dwork first.');
            return;
        }

        const term = this._search.get_text().trim().toLowerCase();
        const rows = this._rows.filter(row => `${row.name}\n${row.path}`.toLowerCase().includes(term));
        if (rows.length === 0) {
            this._note('No matching workspaces.');
            return;
        }
        const limit = Math.max(0, Math.ceil(rows.length / PAGE_SIZE) - 1);
        this._page = Math.min(limit, this._page);
        for (const row of rows.slice(this._page * PAGE_SIZE, (this._page + 1) * PAGE_SIZE)) {
            const item = new PopupMenu.PopupSubMenuMenuItem(plainText(row.name));
            this._section.addMenuItem(item);
            item.menu.addMenuItem(this._infoRow(details(row)));
            item.menu.addMenuItem(this._infoRow(row.path));

            if (row.directory_available) {
                item.menu.addAction('Open workspace folder', () => void this._openFolder(row));
                item.menu.addAction('Start… (review in terminal)', () => void this._launch('up', row));
                item.menu.addAction('Switch… (review in terminal)', () => void this._launch('switch', row));
            }
            item.menu.addAction('Stop… (review in terminal)', () => void this._launch('down', row));
        }
        // Avoid creating thousands of actors if the user registers many projects.
        if (this._page > 0)
            this._pageAction('Previous page', -1);
        if (this._page < limit)
            this._pageAction('Next page', 1);
    }

    _pageAction(label, delta) {
        const item = new PopupMenu.PopupBaseMenuItem({
            reactive: false, activate: false, can_focus: false,
        });
        const button = new St.Button({
            label, style_class: 'button', can_focus: true, x_expand: true,
        });
        button.connect('clicked', () => {
            this._page += delta;
            this._render();
        });
        item.add_child(button);
        this._section.addMenuItem(item);
    }

    async _openFolder(row) {
        const session = this._requests;
        const executable = this._executable;
        if (!executable)
            return;
        try {
            const output = await this._helper(['folder', '--executable=' + executable, row.name, row.path]);
            if (this._requests !== session)
                return;
            const path = JSON.parse(output);
            const file = Gio.File.new_for_path(path);
            await new Promise((resolve, reject) => {
                Gio.AppInfo.launch_default_for_uri_async(
                    file.get_uri(), global.create_app_launch_context(0, -1), null,
                    (_source, result) => {
                        try {
                            Gio.AppInfo.launch_default_for_uri_finish(result);
                            resolve();
                        } catch (error) {
                            reject(error);
                        }
                    });
            });
        } catch (error) {
            if (this._requests === session)
                Main.notify('Dwork', plainText(error.message, 300));
        }
    }

    async _launch(action, row) {
        const session = this._requests;
        const executable = this._executable;
        if (!executable)
            return;
        try {
            await this._helper(['launch', '--executable=' + executable, action, row.name, row.path]);
            // This is a handoff, not proof that anything started or stopped.
            if (this._requests === session)
                Main.notify('Dwork', 'Review the plan and answer Dwork in the terminal. Reopen the menu to refresh status.');
        } catch (error) {
            if (this._requests === session)
                Main.notify('Dwork', plainText(error.message, 300));
        }
    }
}
