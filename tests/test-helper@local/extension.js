// Test only. Turns on the shell's unsafe mode so that the end-to-end test can
// run JavaScript in the shell (org.gnome.Shell.Eval). Never install this.

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

export default class TestHelper extends Extension {
    enable() {
        global.context.unsafe_mode = true;
    }

    disable() {
        global.context.unsafe_mode = false;
    }
}
