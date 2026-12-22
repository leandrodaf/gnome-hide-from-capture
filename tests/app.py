#!/usr/bin/env python3
"""Checks a real program: its windows must be on screen and not in the capture.

    app.py [--settle SECONDS] [--after 'shell command'] -- program [args...]

Starts the program in the test session, waits for its windows and compares,
inside the area of each new window, the screen cast and the screen itself
with how they looked before: the screen must have changed (the window is
there for the user) and the screen cast must not (viewers do not see it).

Reads the stream as DMA-BUF when dmabuf_grab is available, like a browser on
a machine with a GPU would.
"""

import argparse
import json
import os
import subprocess
import sys
import time

import e2e
from e2e import check, log

MONITOR = (1280, 720)


def windows():
    return json.loads(json.loads(e2e.shell_eval("""
        JSON.stringify(global.get_window_actors().map(a => {
            const w = a.meta_window, r = w.get_frame_rect();
            return {
                id: w.get_id(), title: w.get_title(), wm_class: w.get_wm_class(),
                override_redirect: w.is_override_redirect(),
                marked: w.get_exclude_from_capture(),
                skipped: a.get_exclude_from_capture(),
                x: r.x, y: r.y, width: r.width, height: r.height,
            };
        }))
    """)))


def changed(before, after, rect):
    """Share of the pixels inside rect that differ between two frames."""
    (a, stride_a, channels_a, width, height) = before
    (b, stride_b, channels_b, _, _) = after
    x0, y0 = max(rect["x"], 0), max(rect["y"], 0)
    x1 = min(rect["x"] + rect["width"], width, MONITOR[0])
    y1 = min(rect["y"] + rect["height"], height, MONITOR[1])
    total = different = 0
    for y in range(y0, y1):
        for x in range(x0, x1):
            i, j = y * stride_a + x * channels_a, y * stride_b + x * channels_b
            total += 1
            if (abs(a[i] - b[j]) > 8 or abs(a[i + 1] - b[j + 1]) > 8 or
                    abs(a[i + 2] - b[j + 2]) > 8):
                different += 1
    return different / total if total else 0.0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--settle", type=float, default=6.0)
    parser.add_argument("--after", help="command to run once the windows are up")
    parser.add_argument("command", nargs="+")
    args = parser.parse_args()

    e2e.Gst.init(None)
    e2e.shell_eval("Main.overview.hide()")
    time.sleep(1.5)

    grab = os.environ.get("HFC_DMABUF_GRAB")
    if grab and os.access(grab, os.X_OK):
        import dmabuf
        cast = e2e.ScreenCast(pipeline=None)

        def capture():
            info, frame = dmabuf.grab_frame(cast.node, 2.0)
            return frame, info["type"]
    else:
        cast = e2e.ScreenCast()

        def capture():
            return cast.frame(), "memory"

    capture_before, kind = capture()
    screen_before = e2e.on_screen_frame()
    known = {w["id"] for w in windows()}

    log(f"\nstarting: {' '.join(args.command)}")
    process = subprocess.Popen(args.command)
    e2e.children.append(process)

    deadline = time.monotonic() + 30
    new = []
    while time.monotonic() < deadline and not new:
        time.sleep(0.5)
        new = [w for w in windows() if w["id"] not in known]
    check(bool(new), "the program opened a window")
    if not new:
        return 1

    if args.after:
        subprocess.run(args.after, shell=True)
    time.sleep(args.settle)
    new = [w for w in windows() if w["id"] not in known]

    capture_after, kind = capture()
    screen_after = e2e.on_screen_frame()
    log(f"screen cast read as: {kind}")

    for window in new:
        name = f"\"{window['title']}\" [{window['wm_class']}]"
        if window["override_redirect"]:
            name += " (override-redirect)"
        log(f"\nwindow {name} at {window['x']},{window['y']} "
            f"{window['width']}x{window['height']}")
        on_screen = changed(screen_before, screen_after, window)
        in_capture = changed(capture_before, capture_after, window)
        log(f"  changed on screen: {on_screen:.0%}, changed in the capture: {in_capture:.2%}")
        check(window["skipped"], "mutter leaves it out of captures")
        check(on_screen > 0.2, "it is painted on screen")
        check(in_capture < 0.002, "it is NOT in the screen cast")

    log("")
    if e2e.failures:
        log(f"FAILED: {len(e2e.failures)} check(s)")
        return 1
    log("PROGRAM CHECK PASSED")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        for child in e2e.children:
            child.kill()
    sys.exit(code)
