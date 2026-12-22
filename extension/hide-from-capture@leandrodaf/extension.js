// Hide from Capture: marks windows so that mutter leaves them out of screen
// casts. The window stays on screen; only the capture skips it.
//
// The hiding itself is done by mutter (exclude-from-capture.patch). This
// extension only decides which windows carry the mark:
//   - by hand, from the window menu or a keyboard shortcut;
//   - by rule, for the apps listed in the settings;
//   - by a key in the app's .desktop file (X-HideFromCapture=true).
// X11 apps can also mark themselves with the _MUTTER_EXCLUDE_FROM_CAPTURE
// window property, which needs no extension at all.

import Gio from 'gi://Gio';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';

import {Extension, InjectionManager} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import {WindowMenu} from 'resource:///org/gnome/shell/ui/windowMenu.js';

const DESKTOP_KEY = 'X-HideFromCapture';
const KEYBINDING = 'toggle-focused-window';

let warnedUnsupported = false;

export default class HideFromCaptureExtension extends Extension {
    enable() {
        // Without the patch there is nothing to drive. Say so once, since a
        // system update silently brings the stock mutter back.
        if (typeof Meta.Window.prototype.set_exclude_from_capture !== 'function') {
            this._supported = false;
            if (!warnedUnsupported && Main.sessionMode.currentMode === 'user') {
                warnedUnsupported = true;
                Main.notify(
                    'Hide from Capture está inativa',
                    'O mutter instalado não tem o patch. As janelas NÃO estão sendo escondidas das transmissões.');
            }
            return;
        }
        this._supported = true;

        this._settings = this.getSettings();
        this._tracker = Shell.WindowTracker.get_default();

        // Windows this extension marked, and why. Marks that an app put on
        // its own window are never touched.
        this._ruleMarked = new Set();
        this._manualMarked = new Set();
        // Windows the user explicitly showed again; rules leave them alone.
        this._manualShown = new Set();
        this._windowSignals = new Map();

        this._loadRules();
        this._settings.connectObject(
            'changed::hidden-apps', () => {
                this._loadRules();
                this._applyRulesToAll();
            }, this);

        global.display.connectObject(
            'window-created', (_display, window) => this._trackWindow(window), this);
        // The app of a window is often only known a moment after it opens.
        this._tracker.connectObject(
            'tracked-windows-changed', () => this._applyRulesToAll(), this);

        for (const actor of global.get_window_actors())
            this._trackWindow(actor.meta_window);

        this._injectionManager = new InjectionManager();
        const extension = this;
        this._injectionManager.overrideMethod(WindowMenu.prototype, '_buildMenu',
            original => function (window) {
                original.call(this, window);
                extension._addMenuItem(this, window);
            });

        Main.wm.addKeybinding(
            KEYBINDING,
            this._settings,
            Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
            Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW,
            () => {
                const window = global.display.focus_window;
                if (window)
                    this._toggle(window);
            });
    }

    disable() {
        // This extension also runs on the lock screen ("unlock-dialog"): if
        // it were disabled there, every mark would be dropped on lock and
        // hidden windows would show up in a capture that is still running.
        if (!this._supported)
            return;

        Main.wm.removeKeybinding(KEYBINDING);

        this._injectionManager.clear();
        this._injectionManager = null;

        global.display.disconnectObject(this);
        this._tracker.disconnectObject(this);
        this._settings.disconnectObject(this);

        for (const [window, ids] of this._windowSignals)
            ids.forEach(id => window.disconnect(id));
        this._windowSignals = null;

        for (const window of [...this._ruleMarked, ...this._manualMarked])
            window.set_exclude_from_capture(false);

        this._ruleMarked = null;
        this._manualMarked = null;
        this._manualShown = null;
        this._rules = null;
        this._tracker = null;
        this._settings = null;
    }

    _loadRules() {
        this._rules = new Set(
            this._settings.get_strv('hidden-apps')
                .map(rule => rule.trim().toLowerCase())
                .filter(rule => rule.length > 0));
    }

    _trackWindow(window) {
        if (!window || this._windowSignals.has(window))
            return;

        this._windowSignals.set(window, [
            window.connect('notify::wm-class', () => this._applyRules(window)),
            window.connect('notify::gtk-application-id', () => this._applyRules(window)),
            window.connect('unmanaged', () => this._untrackWindow(window)),
        ]);

        this._applyRules(window);
    }

    _untrackWindow(window) {
        this._windowSignals.get(window)?.forEach(id => window.disconnect(id));
        this._windowSignals.delete(window);
        this._ruleMarked.delete(window);
        this._manualMarked.delete(window);
        this._manualShown.delete(window);
    }

    _applyRulesToAll() {
        for (const window of this._windowSignals.keys())
            this._applyRules(window);
    }

    _applyRules(window) {
        if (this._manualShown.has(window))
            return;

        if (this._matchesRule(window)) {
            if (!window.get_exclude_from_capture()) {
                window.set_exclude_from_capture(true);
                this._ruleMarked.add(window);
            }
        } else if (this._ruleMarked.delete(window)) {
            if (!this._manualMarked.has(window))
                window.set_exclude_from_capture(false);
        }
    }

    _matchesRule(window) {
        const app = this._tracker.get_window_app(window);

        if (app?.get_app_info()?.get_boolean(DESKTOP_KEY))
            return true;

        if (this._rules.size === 0)
            return false;

        const names = [
            window.get_wm_class(),
            window.get_wm_class_instance(),
            window.get_gtk_application_id(),
            window.get_sandboxed_app_id(),
            app?.get_id()?.replace(/\.desktop$/, ''),
        ];

        return names.some(name => name && this._rules.has(name.toLowerCase()));
    }

    _toggle(window) {
        const hide = !window.is_excluded_from_capture();

        window.set_exclude_from_capture(hide);

        if (hide) {
            this._manualMarked.add(window);
            this._manualShown.delete(window);
        } else {
            this._manualMarked.delete(window);
            this._ruleMarked.delete(window);
            this._manualShown.add(window);
        }

        // A dialog of a hidden window stays hidden with it, whatever its
        // own mark says.
        const hidden = window.is_excluded_from_capture();
        Main.osdWindowManager.show(
            -1,
            Gio.ThemedIcon.new(hidden ? 'view-conceal-symbolic' : 'view-reveal-symbolic'),
            hidden ? 'Escondida das transmissões' : 'Visível nas transmissões');
    }

    _addMenuItem(menu, window) {
        const item = menu.addAction('Esconder das transmissões', () => this._toggle(window));

        if (window.is_excluded_from_capture()) {
            item.setOrnament(PopupMenu.Ornament.CHECK);
            // Hidden only because the window it belongs to is hidden.
            if (!window.get_exclude_from_capture())
                item.setSensitive(false);
        }

        // Keep "Close" last: put the item above the separator before it.
        if (menu.numMenuItems >= 3)
            menu.moveMenuItem(item, menu.numMenuItems - 3);
    }
}
