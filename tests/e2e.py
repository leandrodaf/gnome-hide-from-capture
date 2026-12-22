#!/usr/bin/env python3
"""End-to-end test of hiding windows from screen capture.

Runs inside a session with a headless GNOME Shell (see session.sh). Records
the monitor through org.gnome.Mutter.ScreenCast, the same path screen sharing
uses, opens windows of known colors and checks which ones are in the frames.
"""

import glob
import json
import os
import subprocess
import sys
import time

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GdkPixbuf, Gio, GLib, Gst  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
EXTENSION = "hide-from-capture@leandrodaf"
SCHEMA = "org.gnome.shell.extensions.hide-from-capture"
PROPERTY = "_MUTTER_EXCLUDE_FROM_CAPTURE"

# One color per window; none of them shows up in the shell itself.
GREEN = (0x00, 0xFF, 0x00)    # plain window
RED = (0xFF, 0x00, 0x00)      # marks itself with the X11 property
MAGENTA = (0xFF, 0x00, 0xFF)  # override-redirect "menu" of the red window
BLUE = (0x00, 0x00, 0xFF)     # hidden by a rule of the extension
CYAN = (0x00, 0xFF, 0xFF)     # hidden by a key in its app's .desktop file

COLORS = (("green", GREEN), ("red", RED), ("magenta", MAGENTA),
          ("blue", BLUE), ("cyan", CYAN))

VISIBLE_MIN = 5000  # pixels of a color for its window to count as shown
HIDDEN_MAX = 20

failures = []
children = []


def log(message):
    print(message, flush=True)


def check(condition, what):
    log(f"  [{'ok' if condition else 'FAIL'}] {what}")
    if not condition:
        failures.append(what)


def count_color(pixels, rowstride, channels, width, height, color):
    total = 0
    for row in range(height):
        start = row * rowstride
        line = pixels[start:start + width * channels]
        r, g, b = line[0::channels], line[1::channels], line[2::channels]
        total += sum(1 for p in zip(r, g, b) if p == color)
    return total


class ScreenCast:
    """A running monitor screen cast, read frame by frame."""

    PIPELINE = "pipewiresrc path={node} ! videoconvert"

    def __init__(self, pipeline=PIPELINE, keep_all=False):
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        self._bus = bus

        reply = bus.call_sync(
            "org.gnome.Mutter.ScreenCast", "/org/gnome/Mutter/ScreenCast",
            "org.gnome.Mutter.ScreenCast", "CreateSession",
            GLib.Variant("(a{sv})", ({},)), None, 0, -1, None)
        self._session = reply.unpack()[0]

        reply = bus.call_sync(
            "org.gnome.Mutter.ScreenCast", self._session,
            "org.gnome.Mutter.ScreenCast.Session", "RecordMonitor",
            GLib.Variant("(sa{sv})", ("", {"cursor-mode": GLib.Variant("u", 0)})),
            None, 0, -1, None)
        stream = reply.unpack()[0]

        node = []
        bus.signal_subscribe(
            "org.gnome.Mutter.ScreenCast",
            "org.gnome.Mutter.ScreenCast.Stream", "PipeWireStreamAdded",
            stream, None, 0,
            lambda *args: node.append(args[5].unpack()[0]))

        bus.call_sync(
            "org.gnome.Mutter.ScreenCast", self._session,
            "org.gnome.Mutter.ScreenCast.Session", "Start",
            None, None, 0, -1, None)

        deadline = time.monotonic() + 10
        context = GLib.MainContext.default()
        while not node and time.monotonic() < deadline:
            context.iteration(False)
            time.sleep(0.02)
        if not node:
            raise RuntimeError("the screen cast gave no PipeWire stream")

        log(f"screen cast running, PipeWire node {node[0]}")
        self.node = node[0]
        self._last = None
        if pipeline is None:  # the caller reads the stream itself
            return

        self._pipeline = Gst.parse_launch(
            pipeline.format(node=self.node) + " ! video/x-raw,format=RGB ! "
            "appsink name=sink sync=false " +
            # keep_all: for a reader that must see every single frame
            ("max-buffers=120 drop=false" if keep_all else "max-buffers=1 drop=true"))
        self._sink = self._pipeline.get_by_name("sink")
        self._pipeline.set_state(Gst.State.PLAYING)

    def frame(self, settle=2.0):
        """The newest frame once the stream has been quiet for a moment."""
        deadline = time.monotonic() + settle
        while time.monotonic() < deadline:
            sample = self._sink.emit("try-pull-sample", 200 * Gst.MSECOND)
            if sample:
                self._last = sample
        if self._last is None:
            raise RuntimeError("the screen cast produced no frame")

        caps = self._last.get_caps().get_structure(0)
        width, height = caps.get_value("width"), caps.get_value("height")
        buffer = self._last.get_buffer()
        ok, info = buffer.map(Gst.MapFlags.READ)
        assert ok
        try:
            data = bytes(info.data)
        finally:
            buffer.unmap(info)
        rowstride = (width * 3 + 3) & ~3
        return data, rowstride, 3, width, height

    def count(self, color, settle=2.0):
        return count_color(*self.frame(settle), color)

    def counts(self, settle=2.0):
        frame = self.frame(settle)
        return {name: count_color(*frame, color) for name, color in COLORS}


def shell_eval(script):
    reply = Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
        "org.gnome.Shell", "/org/gnome/Shell", "org.gnome.Shell", "Eval",
        GLib.Variant("(s)", (script,)), None, 0, -1, None)
    ok, result = reply.unpack()
    if not ok:
        raise RuntimeError(f"shell eval failed: {result}\n{script}")
    return result


def on_screen_frame():
    """What the shell paints for the monitor itself (a screenshot)."""
    path = os.path.join(os.environ.get("HFC_WORK", "/tmp"), "on-screen.png")
    if os.path.exists(path):
        os.unlink(path)
    shell_eval(f"""
        const {{Gio, Shell}} = imports.gi;
        const stream = Gio.File.new_for_path('{path}')
            .replace(null, false, Gio.FileCreateFlags.NONE, null);
        const shot = new Shell.Screenshot();
        shot.screenshot(false, stream, (o, r) => {{
            o.screenshot_finish(r);
            stream.close(null);
        }});
    """)
    deadline = time.monotonic() + 10
    context = GLib.MainContext.default()
    while time.monotonic() < deadline:
        context.iteration(False)
        time.sleep(0.1)
        try:
            pixbuf = GdkPixbuf.Pixbuf.new_from_file(path)
            break
        except GLib.Error:
            continue
    else:
        raise RuntimeError("no screenshot from the shell")
    return (pixbuf.get_pixels(), pixbuf.get_rowstride(), pixbuf.get_n_channels(),
            pixbuf.get_width(), pixbuf.get_height())


def on_screen_counts():
    """Test colors in what the shell paints for the monitor itself."""
    frame = on_screen_frame()
    return {name: count_color(*frame, color) for name, color in COLORS}


def open_window(*args):
    process = subprocess.Popen(
        [sys.executable, os.path.join(HERE, "color_window.py"), *args],
        stdout=subprocess.PIPE, text=True)
    children.append(process)
    return process.stdout.readline().strip()


def xprop(window, *args):
    subprocess.run(["xprop", "-id", window, *args], check=True,
                   stdout=subprocess.DEVNULL)


def shown(n):
    return n >= VISIBLE_MIN


def hidden(n):
    return n <= HIDDEN_MAX


def toggle_by_extension(wm_class):
    shell_eval(f"""
        const extension = Main.extensionManager.lookup('{EXTENSION}').stateObj;
        const actor = global.get_window_actors()
            .find(a => a.meta_window.get_wm_class() === '{wm_class}');
        extension._toggle(actor.meta_window);
    """)


REMOTE_DESKTOP = "org.gnome.Mutter.RemoteDesktop"
KEY_LEFTMETA, KEY_LEFTSHIFT, KEY_H = 125, 42, 35


def press_shortcut(wm_class):
    """Types Super+Shift+H on a window, through the input of a remote desktop."""
    bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    session = bus.call_sync(
        REMOTE_DESKTOP, "/org/gnome/Mutter/RemoteDesktop", REMOTE_DESKTOP,
        "CreateSession", None, None, 0, -1, None).unpack()[0]
    bus.call_sync(REMOTE_DESKTOP, session, REMOTE_DESKTOP + ".Session",
                  "Start", None, None, 0, -1, None)

    shell_eval(f"""
        global.get_window_actors()
            .find(a => a.meta_window.get_wm_class() === '{wm_class}')
            .meta_window.activate(global.get_current_time());
    """)
    time.sleep(0.5)

    def key(code, down):
        bus.call_sync(REMOTE_DESKTOP, session, REMOTE_DESKTOP + ".Session",
                      "NotifyKeyboardKeycode",
                      GLib.Variant("(ub)", (code, down)), None, 0, -1, None)
        time.sleep(0.05)

    for code in (KEY_LEFTMETA, KEY_LEFTSHIFT, KEY_H):
        key(code, True)
    for code in (KEY_H, KEY_LEFTSHIFT, KEY_LEFTMETA):
        key(code, False)

    bus.call_sync(REMOTE_DESKTOP, session, REMOTE_DESKTOP + ".Session",
                  "Stop", None, None, 0, -1, None)


MENU_LABEL = "Esconder das transmissões"

OPEN_WINDOW_MENU = """
    const actor = global.get_window_actors()
        .find(a => a.meta_window.get_wm_class() === '%s');
    Main.wm._windowMenuManager.showWindowMenuForWindow(
        actor.meta_window, Meta.WindowMenuType.WM,
        {x: 200, y: 200, width: 1, height: 1});
"""

# Runs once the menu finished opening, as a person would use it.
USE_WINDOW_MENU = """
    const menu = Main.wm._windowMenuManager._manager.activeMenu;
    const items = menu._getMenuItems();
    const item = items.find(i => i.label?.text === '%s');
    const result = {
        labels: items.map(i => i.label?.text ?? ''),
        checked: item?._ornament === 2,
    };
    if (%s)
        item.activate(null);
    else
        menu.close();
    JSON.stringify(result)
"""


def use_window_menu(wm_class, activate):
    shell_eval(OPEN_WINDOW_MENU % wm_class)
    time.sleep(1.0)
    result = json.loads(json.loads(shell_eval(
        USE_WINDOW_MENU % (MENU_LABEL, "true" if activate else "false"))))
    time.sleep(1.0)
    return result


def window_menu(wm_class, activate=False):
    """Opens the window menu of a window; returns the labels of its items."""
    return use_window_menu(wm_class, activate)["labels"]


def window_menu_item_checked(wm_class):
    return use_window_menu(wm_class, False)["checked"]


def preferences_open():
    """Opens the preferences window; returns the open windows, by title."""
    process = subprocess.Popen(["gnome-extensions", "prefs", EXTENSION],
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True)
    titles = []
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        titles = json.loads(shell_eval(
            "global.get_window_actors().map(a => "
            "`${a.meta_window.get_title()} [${a.meta_window.get_wm_class()}]`)"))
        if any("Hide from Capture" in t for t in titles):
            break
        time.sleep(0.5)
    try:
        output, _ = process.communicate(timeout=1)
        if output.strip():
            log(f"  gnome-extensions: {output.strip()}")
    except subprocess.TimeoutExpired:
        children.append(process)
    return titles


def main():
    Gst.init(None)

    state = shell_eval(
        f"Main.extensionManager.lookup('{EXTENSION}')?.state ?? -1")
    check(state == "1", f"extension is enabled in the shell (state {state})")
    check(shell_eval("typeof Meta.Window.prototype.set_exclude_from_capture") == '"function"',
          "this mutter has the exclude-from-capture API")

    shell_eval("Main.overview.hide()")
    time.sleep(1.5)

    cast = ScreenCast()

    log("\n1. empty desktop")
    counts = cast.counts()
    check(all(hidden(n) for n in counts.values()), f"no test color yet {counts}")

    log("\n2. windows open: green plain, red marks itself, blue hidden by rule, "
        "cyan hidden by its .desktop file")
    subprocess.run(["gsettings", "--schemadir", SCHEMA_DIR, "set", SCHEMA,
                    "hidden-apps", "['Test-Blue']"], check=True)

    green = open_window("--color", "00ff00", "--wm-class", "test-green",
                        "--geometry", "300x300+60+120")
    red = open_window("--color", "ff0000", "--wm-class", "test-red",
                      "--geometry", "300x300+480+120", "--exclude",
                      "--popup", "ff00ff@200x150+480+500")
    blue = open_window("--color", "0000ff", "--wm-class", "test-blue",
                       "--geometry", "300x300+900+120")
    del blue
    open_window("--color", "00ffff", "--wm-class", "test-cyan",
                "--geometry", "200x200+60+470")

    counts = cast.counts(settle=4.0)
    log(f"  capture: {counts}")
    check(shown(counts["green"]), "plain window is in the capture")
    check(hidden(counts["red"]), "window with the X11 property is NOT in the capture")
    check(hidden(counts["magenta"]), "its override-redirect menu is NOT in the capture")
    check(hidden(counts["blue"]), "window hidden by an extension rule is NOT in the capture")
    check(hidden(counts["cyan"]), "window of an app with X-HideFromCapture is NOT in the capture")

    screen = on_screen_counts()
    log(f"  on screen: {screen}")
    check(all(shown(n) for n in screen.values()),
          "all the windows are still painted on screen")

    log("\n3. the red window removes its property")
    xprop(red, "-remove", PROPERTY)
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(shown(counts["red"]), "red window is back in the capture")
    check(shown(counts["magenta"]), "its menu is back too")
    check(hidden(counts["blue"]), "blue window stays hidden")

    log("\n4. the rule is removed from the settings")
    subprocess.run(["gsettings", "--schemadir", SCHEMA_DIR, "set", SCHEMA,
                    "hidden-apps", "[]"], check=True)
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(shown(counts["blue"]), "blue window is back in the capture")

    log("\n5. the property is set on the green window from outside")
    xprop(green, "-f", PROPERTY, "32c", "-set", PROPERTY, "1")
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(hidden(counts["green"]), "green window left the capture")
    check(shown(counts["red"]) and shown(counts["blue"]), "the others stay")

    log("\n6. toggle by hand (what the window menu and the shortcut do)")
    toggle_by_extension("test-blue")
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(hidden(counts["blue"]), "blue window hidden by hand")
    toggle_by_extension("test-blue")
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(shown(counts["blue"]), "blue window shown again by hand")

    log("\n6b. the item in the window menu")
    labels = window_menu("test-red", activate=True)
    log(f"  menu: {labels}")
    check(labels[-3:] == [MENU_LABEL, "", "Close"],
          "the item sits right above the separator and Close")
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(hidden(counts["red"]) and hidden(counts["magenta"]),
          "choosing it hides the red window and its menu")
    check(window_menu_item_checked("test-red"),
          "the item shows a check mark on a hidden window")
    window_menu("test-red", activate=True)
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(shown(counts["red"]), "choosing it again shows the window")

    log("\n6c. the keyboard shortcut, Super+Shift+H on the focused window")
    press_shortcut("test-blue")
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(hidden(counts["blue"]), "the shortcut hides the focused window")
    check(shown(counts["red"]), "and only that one")
    press_shortcut("test-blue")
    counts = cast.counts()
    log(f"  capture: {counts}")
    check(shown(counts["blue"]), "the shortcut again shows it")

    log("\n7. overview (windows are painted through clones there)")
    toggle_by_extension("test-blue")
    shell_eval("Main.overview.show()")
    counts = cast.counts(settle=4.0)
    log(f"  capture: {counts}")
    check(hidden(counts["green"]) and hidden(counts["blue"]),
          "hidden windows do not leak through the overview")
    check(counts["red"] > 500, "a visible window does show in the overview")
    shell_eval("Main.overview.hide()")

    log("\n8. disabling the extension gives back what it hid")
    time.sleep(1.5)
    shell_eval(f"Main.extensionManager.disableExtension('{EXTENSION}')")
    counts = cast.counts(settle=3.0)
    log(f"  capture: {counts}")
    check(shown(counts["blue"]), "blue window (hidden by the extension) is back")
    check(shown(counts["cyan"]), "cyan window (hidden by the extension) is back")
    check(hidden(counts["green"]), "green window (marked by X11 property) stays hidden")

    log("\n9. preferences window")
    titles = preferences_open()
    log(f"  windows: {titles}")
    check(any("Hide from Capture" in t for t in titles),
          "the preferences window opens")

    log("")
    if failures:
        log(f"FAILED: {len(failures)} check(s)")
        for failure in failures:
            log(f"  - {failure}")
        return 1
    log("ALL CHECKS PASSED")
    return 0


SCHEMA_DIR = glob.glob(os.path.expanduser(
    f"~/.local/share/gnome-shell/extensions/{EXTENSION}/schemas"))[0]

if __name__ == "__main__":
    try:
        code = main()
    finally:
        for child in children:
            child.kill()
    sys.exit(code)
