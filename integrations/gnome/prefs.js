// SPDX-License-Identifier: GPL-2.0-or-later
import Adw from 'gi://Adw';
import Gio from 'gi://Gio';
import {ExtensionPreferences} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

export default class DworkPreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();
        const page = new Adw.PreferencesPage({title: 'Dwork', icon_name: 'folder-symbolic'});
        const group = new Adw.PreferencesGroup({
            title: 'Local CLI',
            description: 'Dwork is installed separately. Lifecycle plans open in your terminal for confirmation.',
        });
        const executable = new Adw.EntryRow({title: 'Dwork executable (absolute path; empty = automatic)'});
        settings.bind('executable', executable, 'text', Gio.SettingsBindFlags.DEFAULT);
        group.add(executable);
        page.add(group);
        window.add(page);
    }
}
