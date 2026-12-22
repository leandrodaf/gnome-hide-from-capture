#!/usr/bin/env python3
"""Native Wayland programs, and whether a hidden window ever leaks a frame.

e2e.py opens X11 windows and looks at the capture once things settle. This
test opens native Wayland windows (GTK 4) and looks at every single frame of
the screen cast: a window meant to be hidden must not show up even in the
first frame after it opens.

A Wayland window is hidden from outside, by the extension, or by the program
itself through the D-Bus service org.gnome.Mutter.CaptureExclusion; the
latter is tested with the extension turned off.
"""

import os
import signal
import subprocess
import sys
import threading
import time

import e2e
from e2e import check, log, Gio, GLib, Gst

YELLOW = (0xFF, 0xFF, 0x00)   # hidden by a rule set before it starts
ORANGE = (0xFF, 0x80, 0x00)   # hidden by X-HideFromCapture in its .desktop
PURPLE = (0x80, 0x00, 0xFF)   # not hidden: shows the watcher does see windows
RED = e2e.RED                 # X11 window that marks itself before mapping
TEAL = (0x00, 0xFF, 0x80)     # Wayland program that hides itself through D-Bus
PINK = (0xFF, 0x00, 0x80)     # X11 program that hides itself through D-Bus

COLORS = {"yellow": YELLOW, "orange": ORANGE, "purple": PURPLE, "red": RED,
          "teal": TEAL, "pink": PINK}

SERVICE = "org.gnome.Mutter.CaptureExclusion"
SERVICE_PATH = "/org/gnome/Mutter/CaptureExclusion"
STEP = 8  # look at one pixel in STEP, in both directions


class Watcher(threading.Thread):
    """Reads every frame of the screen cast; keeps the most of each color seen."""

    def __init__(self, cast):
        super().__init__(daemon=True)
        self._cast = cast
        self._running = True
        self.frames = 0
        self.most = dict.fromkeys(COLORS, 0)

    def run(self):
        sink = self._cast._sink
        while self._running:
            sample = sink.emit("try-pull-sample", 100 * Gst.MSECOND)
            if not sample:
                continue
            caps = sample.get_caps().get_structure(0)
            width, height = caps.get_value("width"), caps.get_value("height")
            buffer = sample.get_buffer()
            ok, info = buffer.map(Gst.MapFlags.READ)
            if not ok:
                continue
            try:
                data = bytes(info.data)
            finally:
                buffer.unmap(info)
            rowstride = (width * 3 + 3) & ~3
            seen = dict.fromkeys(COLORS, 0)
            for row in range(0, height, STEP):
                line = data[row * rowstride:row * rowstride + width * 3]
                pixels = zip(line[0::3 * STEP], line[1::3 * STEP], line[2::3 * STEP])
                for pixel in pixels:
                    for name, color in COLORS.items():
                        if pixel == color:
                            seen[name] += 1
            self.frames += 1
            for name, count in seen.items():
                self.most[name] = max(self.most[name], count)

    def reset(self):
        self.frames = 0
        self.most = dict.fromkeys(COLORS, 0)

    def stop(self):
        self._running = False
        self.join()


def open_gtk(app_id, color, backend="wayland", self_exclude=False):
    environment = dict(os.environ, GDK_BACKEND=backend, GSK_RENDERER="cairo")
    if backend == "wayland":
        environment.pop("DISPLAY", None)
    command = [sys.executable, os.path.join(e2e.HERE, "wayland_window.py"),
               "--app-id", app_id, "--color", color]
    if self_exclude:
        command.append("--self-exclude")
    process = subprocess.Popen(command, env=environment)
    e2e.children.append(process)
    return process


def open_wayland(app_id, color):
    return open_gtk(app_id, color)


def service_property(name):
    reply = Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
        SERVICE, SERVICE_PATH, "org.freedesktop.DBus.Properties", "Get",
        GLib.Variant("(ss)", (SERVICE, name)), None, 0, -1, None)
    return reply.unpack()[0]


def window_state(app_id):
    """Whether the window of an application exists and is left out of captures."""
    return e2e.shell_eval(f"""
        const actor = global.get_window_actors().find(a =>
            a.meta_window.get_gtk_application_id() === '{app_id}' ||
            a.meta_window.get_wm_class() === '{app_id}');
        !actor ? 'missing' :
            `${{actor.meta_window.get_client_type() === Meta.WindowClientType.WAYLAND
                ? 'wayland' : 'x11'}} ${{actor.get_exclude_from_capture() ? 'hidden' : 'shown'}}`
    """).strip('"')


def on_screen(color):
    return e2e.count_color(*e2e.on_screen_frame(), color)


def main():
    Gst.init(None)
    e2e.shell_eval("Main.overview.hide()")
    time.sleep(1.5)

    cast = e2e.ScreenCast(keep_all=True)
    watcher = Watcher(cast)
    watcher.start()
    time.sleep(2.0)

    log("\n1. a native Wayland window that is not hidden (the watcher must see it)")
    open_wayland("test.hfc.Plain", "8000ff")
    time.sleep(4.0)
    state = window_state("test.hfc.Plain")
    log(f"  window: {state}; frames read: {watcher.frames}; most seen: {watcher.most}")
    check(state == "wayland shown", "it is a native Wayland window, not hidden")
    check(watcher.most["purple"] > 100, "the watcher sees it in the screen cast")

    log("\n2. a native Wayland window hidden by a rule of the extension")
    subprocess.run(["gsettings", "--schemadir", e2e.SCHEMA_DIR, "set", e2e.SCHEMA,
                    "hidden-apps", "['test.hfc.Rule']"], check=True)
    time.sleep(1.0)
    watcher.reset()
    open_wayland("test.hfc.Rule", "ffff00")
    time.sleep(4.0)
    state = window_state("test.hfc.Rule")
    log(f"  window: {state}; frames read: {watcher.frames}; most seen: {watcher.most}")
    check(state == "wayland hidden", "mutter leaves it out of captures")
    check(watcher.frames > 0, "the screen cast kept producing frames")
    check(watcher.most["yellow"] == 0,
          "it was in NO frame of the screen cast, not even while opening")
    check(on_screen(YELLOW) > 5000, "it is painted on screen")

    log("\n3. a native Wayland window hidden by X-HideFromCapture in its .desktop file")
    watcher.reset()
    open_wayland("test.hfc.Desktop", "ff8000")
    time.sleep(4.0)
    state = window_state("test.hfc.Desktop")
    log(f"  window: {state}; frames read: {watcher.frames}; most seen: {watcher.most}")
    check(state == "wayland hidden", "mutter leaves it out of captures")
    check(watcher.most["orange"] == 0,
          "it was in NO frame of the screen cast, not even while opening")
    check(on_screen(ORANGE) > 5000, "it is painted on screen")

    log("\n4. an X11 window that marks itself before it is shown")
    watcher.reset()
    e2e.open_window("--color", "ff0000", "--wm-class", "test-red",
                    "--geometry", "300x300+60+120", "--exclude")
    time.sleep(4.0)
    state = window_state("test-red")
    log(f"  window: {state}; frames read: {watcher.frames}; most seen: {watcher.most}")
    check(state == "x11 hidden", "mutter leaves it out of captures")
    check(watcher.most["red"] == 0,
          "it was in NO frame of the screen cast, not even while opening")
    check(on_screen(RED) > 5000, "it is painted on screen")

    subprocess.run(["gsettings", "--schemadir", e2e.SCHEMA_DIR, "set", e2e.SCHEMA,
                    "hidden-apps", "[]"], check=True)

    log("\n5. the D-Bus service a program uses to hide itself")
    try:
        version, effective = service_property("Version"), service_property("Effective")
    except GLib.Error as error:
        version, effective = None, None
        log(f"  {error.message}")
    log(f"  Version: {version}, Effective: {effective}")
    check(version == 1, "org.gnome.Mutter.CaptureExclusion is there, version 1")
    check(effective is True, "it reports that hiding is effective in this session")

    # From here on nothing but the program's own request can hide a window.
    e2e.shell_eval(f"Main.extensionManager.disableExtension('{e2e.EXTENSION}')")
    time.sleep(1.0)

    log("\n6. a native Wayland program that hides itself, with the extension off")
    watcher.reset()
    teal = open_gtk("test.hfc.Self", "00ff80", self_exclude=True)
    time.sleep(4.0)
    state = window_state("test.hfc.Self")
    log(f"  window: {state}; frames read: {watcher.frames}; most seen: {watcher.most}")
    check(state == "wayland hidden", "mutter leaves it out of captures")
    check(watcher.most["teal"] == 0,
          "it was in NO frame of the screen cast, not even while opening")
    check(on_screen(TEAL) > 5000, "it is painted on screen")

    log("\n7. the same program asks to be shown again")
    teal.send_signal(signal.SIGUSR1)
    time.sleep(3.0)
    state = window_state("test.hfc.Self")
    log(f"  window: {state}; most seen: {watcher.most}")
    check(state == "wayland shown", "mutter no longer leaves it out")
    check(watcher.most["teal"] > 100, "it is in the screen cast now")

    log("\n8. an X11 program that hides itself the same way (no window property)")
    watcher.reset()
    open_gtk("test.hfc.SelfX11", "ff0080", backend="x11", self_exclude=True)
    time.sleep(4.0)
    state = window_state("test.hfc.SelfX11")
    log(f"  window: {state}; frames read: {watcher.frames}; most seen: {watcher.most}")
    check(state == "x11 hidden", "mutter leaves it out of captures")
    check(watcher.most["pink"] == 0,
          "it was in NO frame of the screen cast, not even while opening")
    check(on_screen(PINK) > 5000, "it is painted on screen")

    log("\n9. a program that asked to be hidden and then exits")
    for child in e2e.children:
        child.kill()
    for child in e2e.children:
        child.wait()
    time.sleep(1.5)
    watcher.reset()
    open_wayland("test.hfc.Plain", "8000ff")
    time.sleep(4.0)
    state = window_state("test.hfc.Plain")
    log(f"  window: {state}; most seen: {watcher.most}")
    check(state == "wayland shown" and watcher.most["purple"] > 100,
          "a plain window opened afterwards is not hidden by leftovers")

    watcher.stop()
    e2e.shell_eval(f"Main.extensionManager.enableExtension('{e2e.EXTENSION}')")
    time.sleep(1.0)

    log("")
    if e2e.failures:
        log(f"FAILED: {len(e2e.failures)} check(s)")
        for failure in e2e.failures:
            log(f"  - {failure}")
        return 1
    log("ALL WAYLAND CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        for child in e2e.children:
            child.kill()
    sys.exit(code)
