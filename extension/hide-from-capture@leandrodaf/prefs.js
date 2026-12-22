// Preferences: the list of apps whose windows are always hidden from capture.

import Adw from 'gi://Adw';
import Gtk from 'gi://Gtk';

import {ExtensionPreferences} from 'resource:///org/gnome/Shell/Extensions/js/extensions/prefs.js';

const KEY = 'hidden-apps';

export default class HideFromCapturePreferences extends ExtensionPreferences {
    fillPreferencesWindow(window) {
        const settings = this.getSettings();

        const page = new Adw.PreferencesPage();
        window.add(page);

        const group = new Adw.PreferencesGroup({
            title: 'Apps sempre escondidos',
            description:
                'Janelas destes apps ficam fora das transmissões de tela assim que abrem. ' +
                'Use a classe da janela (WM_CLASS) ou o id do app, sem diferenciar maiúsculas. ' +
                'Para descobrir a classe: xprop WM_CLASS e clique na janela.',
        });
        page.add(group);

        const entry = new Adw.EntryRow({
            title: 'Classe da janela ou id do app',
            show_apply_button: true,
        });
        group.add(entry);

        const rows = [];
        const rebuild = () => {
            rows.splice(0).forEach(row => group.remove(row));

            for (const name of settings.get_strv(KEY)) {
                const row = new Adw.ActionRow({title: name});
                const remove = new Gtk.Button({
                    icon_name: 'user-trash-symbolic',
                    valign: Gtk.Align.CENTER,
                    tooltip_text: 'Remover',
                    css_classes: ['flat'],
                });
                remove.connect('clicked', () => {
                    settings.set_strv(KEY, settings.get_strv(KEY).filter(n => n !== name));
                });
                row.add_suffix(remove);
                group.add(row);
                rows.push(row);
            }
        };

        entry.connect('apply', () => {
            const name = entry.text.trim();
            const current = settings.get_strv(KEY);

            if (name && !current.some(n => n.toLowerCase() === name.toLowerCase()))
                settings.set_strv(KEY, [...current, name]);

            entry.text = '';
        });

        settings.connect(`changed::${KEY}`, rebuild);
        rebuild();

        const help = new Adw.PreferencesGroup({
            title: 'Outras formas de esconder',
            description:
                'Menu da janela (clique direito na barra de título): "Esconder das transmissões". ' +
                'Atalho: Super+Shift+H esconde ou mostra a janela em foco. ' +
                'Um app X11 pode se esconder sozinho com a propriedade _MUTTER_EXCLUDE_FROM_CAPTURE = 1.',
        });
        page.add(help);
    }
}
