#!/usr/bin/env python3
"""Opens a GTK 4 window filled with one color; a native Wayland one by default.

Wayland has no window property a program could set to mark itself, as
color_window.py does on X11. Such a window is hidden either from outside, by
a rule of the extension or a key in its .desktop file (both matched by the
application id given here), or by the program itself with --self-exclude:
a call to org.gnome.Mutter.CaptureExclusion before the window is shown.

With --self-exclude, SIGUSR1 makes the program ask to be shown again.
"""

import argparse
import signal
import sys

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("Gtk", "4.0")
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

SERVICE = "org.gnome.Mutter.CaptureExclusion"
PATH = "/org/gnome/Mutter/CaptureExclusion"


def capture_exclusion(app, method):
    app.get_dbus_connection().call_sync(
        SERVICE, PATH, SERVICE, method, None, None, 0, -1, None)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-id", required=True)
    parser.add_argument("--color", required=True, help="RRGGBB")
    parser.add_argument("--self-exclude", action="store_true",
                        help="ask mutter to leave this program out of captures")
    args = parser.parse_args()

    app = Gtk.Application(application_id=args.app_id)

    def include_again():
        capture_exclusion(app, "IncludeClient")
        return GLib.SOURCE_CONTINUE

    def activate(app):
        if args.self_exclude:
            # Before any window exists, so not even its first frame is captured.
            capture_exclusion(app, "ExcludeClient")
            GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, signal.SIGUSR1, include_again)

        css = Gtk.CssProvider()
        css.load_from_data(
            f"window, window * {{ background: #{args.color}; }}".encode())
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
        window = Gtk.ApplicationWindow(application=app, title=args.app_id)
        window.set_decorated(False)
        window.set_default_size(400, 300)
        window.present()

    app.connect("activate", activate)
    return app.run([])


if __name__ == "__main__":
    sys.exit(main())
