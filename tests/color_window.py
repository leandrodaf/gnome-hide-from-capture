#!/usr/bin/env python3
"""Opens a plain X11 window filled with one color and keeps it open.

Used by the end-to-end test: each window has a color that appears nowhere
else on screen, so a captured frame tells which windows are in it.
"""

import argparse
import sys

from Xlib import X, Xatom, Xutil, display

EXCLUDE_FROM_CAPTURE = "_MUTTER_EXCLUDE_FROM_CAPTURE"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--color", required=True, help="RRGGBB")
    parser.add_argument("--wm-class", required=True)
    parser.add_argument("--geometry", default="300x300+100+100")
    parser.add_argument("--exclude", action="store_true",
                        help="mark the window as excluded from capture")
    parser.add_argument("--popup", metavar="RRGGBB@WxH+X+Y",
                        help="also open an override-redirect window, like a "
                             "menu, from this same client")
    args = parser.parse_args()

    size, _, pos = args.geometry.partition("+")
    width, height = (int(v) for v in size.split("x"))
    x, y = (int(v) for v in pos.split("+")) if pos else (0, 0)

    dpy = display.Display()
    screen = dpy.screen()
    window = screen.root.create_window(
        x, y, width, height, 0, screen.root_depth,
        X.InputOutput, X.CopyFromParent,
        background_pixel=int(args.color, 16),
        event_mask=X.StructureNotifyMask,
    )
    window.set_wm_class(args.wm_class, args.wm_class)
    window.set_wm_name(args.wm_class)
    # Ask the window manager to honor the position, so windows do not overlap.
    window.set_wm_normal_hints(
        flags=Xutil.USPosition | Xutil.USSize,
        x=x, y=y, width=width, height=height)

    if args.exclude:
        window.change_property(
            dpy.intern_atom(EXCLUDE_FROM_CAPTURE), Xatom.CARDINAL, 32, [1])

    window.map()

    if args.popup:
        color, _, geometry = args.popup.partition("@")
        psize, _, ppos = geometry.partition("+")
        pwidth, pheight = (int(v) for v in psize.split("x"))
        px, py = (int(v) for v in ppos.split("+"))
        # No WM_TRANSIENT_FOR on purpose: many toolkits leave it out.
        popup = screen.root.create_window(
            px, py, pwidth, pheight, 0, screen.root_depth,
            X.InputOutput, X.CopyFromParent,
            background_pixel=int(color, 16),
            override_redirect=1,
        )
        popup.map()

    dpy.flush()

    # The test reads the window id to change its properties later.
    print(hex(window.id), flush=True)

    while True:
        dpy.next_event()


if __name__ == "__main__":
    sys.exit(main())
