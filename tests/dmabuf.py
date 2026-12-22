#!/usr/bin/env python3
"""The same idea as e2e.py, on the path a GPU machine really uses.

Browsers and OBS ask the screen cast for DMA-BUF buffers: frames stay on the
GPU instead of being copied to memory. The GStreamer element e2e.py reads
with only takes memory buffers, so this test reads the stream with
dmabuf_grab (see dmabuf_grab.c), which negotiates DMA-BUF like OBS does.

Needs a GPU: run it through host-run.sh, not in the container.
"""

import os
import subprocess
import sys
import time

import e2e
from e2e import check, hidden, log, open_window, shown, xprop

GRAB = os.environ.get("HFC_DMABUF_GRAB", os.path.join(e2e.HERE, "dmabuf_grab"))
WORK = os.environ.get("HFC_WORK", "/tmp")


def grab_frame(node, seconds=3.0):
    """The newest frame, and how it was delivered."""
    path = os.path.join(WORK, "dmabuf-frame.rgba")
    for _ in range(3):
        result = subprocess.run([GRAB, str(node), str(seconds), path],
                                capture_output=True, text=True)
        if result.returncode != 4:  # 4: no usable frame, connect again
            break
    if result.returncode not in (0, 3):
        raise RuntimeError(f"dmabuf_grab failed: {result.stderr.strip()}")
    info = dict(item.split("=") for item in result.stdout.split())
    width, height = int(info["width"]), int(info["height"])
    with open(path, "rb") as file:
        pixels = file.read()
    return info, (pixels, width * 4, 4, width, height)


def grab(node, seconds=3.0):
    """Test colors in the newest frame, and how the frame was delivered."""
    info, frame = grab_frame(node, seconds)
    return info, {name: e2e.count_color(*frame, color)
                  for name, color in e2e.COLORS}


def main():
    e2e.Gst.init(None)
    e2e.shell_eval("Main.overview.hide()")
    time.sleep(1.5)

    cast = e2e.ScreenCast(pipeline=None)

    log("\n1. empty desktop, read as DMA-BUF")
    info, counts = grab(cast.node)
    log(f"  stream: {info}")
    check(info["type"] == "dmabuf", "the screen cast delivers DMA-BUF frames")
    check(all(hidden(n) for n in counts.values()), f"no test color yet {counts}")

    log("\n2. green plain window, red window that marks itself (with a menu)")
    green = open_window("--color", "00ff00", "--wm-class", "test-green",
                        "--geometry", "300x300+60+120")
    red = open_window("--color", "ff0000", "--wm-class", "test-red",
                      "--geometry", "300x300+480+120", "--exclude",
                      "--popup", "ff00ff@200x150+480+500")
    info, counts = grab(cast.node, 4.0)
    log(f"  capture: {counts} ({info['type']}, {info['frames']} frames)")
    check(info["type"] == "dmabuf", "still DMA-BUF with a hidden window around")
    check(shown(counts["green"]), "plain window is in the capture")
    check(hidden(counts["red"]), "window with the X11 property is NOT in the capture")
    check(hidden(counts["magenta"]), "its override-redirect menu is NOT in the capture")

    screen = e2e.on_screen_counts()
    log(f"  on screen: {screen}")
    check(shown(screen["green"]) and shown(screen["red"]) and shown(screen["magenta"]),
          "all the windows are painted on screen")

    log("\n3. a window that opens while another one is hidden")
    open_window("--color", "0000ff", "--wm-class", "test-blue",
                "--geometry", "300x300+900+120")
    info, counts = grab(cast.node)
    log(f"  capture: {counts} ({info['type']}, {info['frames']} frames)")
    check(shown(counts["blue"]), "the new window reaches the capture")
    check(hidden(counts["red"]) and hidden(counts["magenta"]),
          "the hidden window stays out")

    log("\n4. the red window removes its property")
    xprop(red, "-remove", e2e.PROPERTY)
    info, counts = grab(cast.node)
    log(f"  capture: {counts} ({info['type']}, {info['frames']} frames)")
    check(shown(counts["red"]) and shown(counts["magenta"]),
          "red window and its menu are back in the capture")

    log("\n5. the property is set on the green window from outside")
    xprop(green, "-f", e2e.PROPERTY, "32c", "-set", e2e.PROPERTY, "1")
    info, counts = grab(cast.node)
    log(f"  capture: {counts} ({info['type']}, {info['frames']} frames)")
    check(hidden(counts["green"]), "green window left the capture")
    check(shown(counts["red"]) and shown(counts["blue"]), "the others stay")

    log("\n6. overview")
    e2e.shell_eval("Main.overview.show()")
    info, counts = grab(cast.node, 4.0)
    log(f"  capture: {counts} ({info['type']}, {info['frames']} frames)")
    check(hidden(counts["green"]), "the hidden window does not leak through the overview")
    check(counts["red"] > 500, "a visible window does show in the overview")
    e2e.shell_eval("Main.overview.hide()")

    log("")
    if e2e.failures:
        log(f"FAILED: {len(e2e.failures)} check(s)")
        for failure in e2e.failures:
            log(f"  - {failure}")
        return 1
    log("ALL DMA-BUF CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        code = main()
    finally:
        for child in e2e.children:
            child.kill()
    sys.exit(code)
