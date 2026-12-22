# gnome-hide-from-capture

Hide windows from screen sharing on GNOME. A hidden window stays on your screen, but people
watching your full-screen share, or a screen recording, do not see it. This is what
`WDA_EXCLUDEFROMCAPTURE` does on Windows; GNOME has no such feature.

It is made of a patch to mutter (GNOME's compositor) and a GNOME Shell extension.

## Requirements

| | |
| --- | --- |
| System | Ubuntu 24.04 (GNOME 46, mutter 46.2), up to date |
| Session | **Wayland** ("Ubuntu on Wayland" at the login screen). Nothing is hidden in an X11 session. |
| To install | `git` and `sudo` |

Other distributions and other GNOME versions are not supported: the packages are built for
Ubuntu 24.04, and the patch was written against mutter 46.2.

## Quick start

1. Get the code:

   ```bash
   git clone https://github.com/leandrodaf/gnome-hide-from-capture.git && cd gnome-hide-from-capture
   ```

2. Install. This downloads the patched mutter packages that match your system, replaces the
   mutter packages you have with them, and installs the extension. It asks for your `sudo`
   password.

   ```bash
   ./install.sh
   ```

3. Log out. At the login screen, click your user, click the gear in the bottom-right corner,
   choose **Ubuntu on Wayland**, and log in.

4. Check that it is active (see [Check that it works](#check-that-it-works)).

If the installer says there are no ready-made packages for your mutter, update the system
(`sudo apt update && sudo apt upgrade`) and run it again.

## Hide a window

Pick whichever fits. The window disappears from the share at once and stays on your screen.

| How | What to do |
| --- | --- |
| Keyboard shortcut | Focus the window and press `Super+Shift+H`. Press again to show it. |
| Window menu | Right-click the title bar and choose **Esconder das transmissões** ("hide from screen sharing"). A check mark shows it is hidden. |
| Always hide an app | Add the app to the extension's list (below). |
| From the app's `.desktop` file | Add the line `X-HideFromCapture=true`. |
| From the app itself | See [Make your app hide itself](#make-your-app-hide-itself). |

Dialogs, menus and tooltips of a hidden window are hidden with it.

### Always hide an app

Add the app's window class (`WM_CLASS`) or application id to the `hidden-apps` list, either in
the extension's preferences or from a terminal:

```bash
gsettings --schemadir ~/.local/share/gnome-shell/extensions/hide-from-capture@leandrodaf/schemas set org.gnome.shell.extensions.hide-from-capture hidden-apps "['my-app']"
```

The preferences window needs the `gnome-shell-extension-prefs` package.

### Hide any X11 window from a terminal

Run this, then click the window:

```bash
xprop -f _MUTTER_EXCLUDE_FROM_CAPTURE 32c -set _MUTTER_EXCLUDE_FROM_CAPTURE 1
```

## Check that it works

After logging in on Wayland:

1. The session is Wayland. This prints `wayland`:

   ```bash
   echo $XDG_SESSION_TYPE
   ```

2. The patched mutter is running and hiding is in effect. This prints `(<true>,)`:

   ```bash
   gdbus call --session --dest org.gnome.Mutter.CaptureExclusion --object-path /org/gnome/Mutter/CaptureExclusion --method org.freedesktop.DBus.Properties.Get org.gnome.Mutter.CaptureExclusion Effective
   ```

   An error saying the name "was not provided by any .service files" means the mutter that is
   running does not have the patch: install again, then log out and in.

3. Start sharing your **entire screen** (Google Meet, OBS, or GNOME's own screen recording),
   focus any window and press `Super+Shift+H`. The window leaves the share and stays on your
   screen.

## What is hidden and what is not

| Capture | A hidden window |
| --- | --- |
| Sharing the entire screen (Meet, Discord, Zoom, OBS, remote desktop) | is left out |
| GNOME's own screen recording (screen or area) | is left out |
| Sharing a single window | no change: only the chosen window is shared |
| Screenshots (Print Screen) | **is visible**: screenshots are not changed |
| Any capture in an **X11** session | **is visible**: X11 programs read the screen straight from the X server |
| Virtual monitors (a screen extended over the network) | **is visible** |

Only **windows** are hidden. What GNOME itself draws for a program is still in the share: its
notifications, its icon in the top bar and the dock, the microphone-in-use indicator and its
name in Alt+Tab. A program that must go unnoticed should avoid system notifications and show
its messages inside its own window.

## Make your app hide itself

The patched mutter offers a D-Bus service on the session bus. It works for X11 and native
Wayland programs and does not need the extension.

| | |
| --- | --- |
| Name and interface | `org.gnome.Mutter.CaptureExclusion` |
| Object | `/org/gnome/Mutter/CaptureExclusion` |
| `ExcludeClient()` | hides **all** windows of the calling process from screen sharing, including the ones it opens later |
| `IncludeClient()` | undoes it |
| `Version` (u) | version of the interface, currently 1 |
| `Effective` (b) | whether hiding really works in this session |

Rules:

- Call it from the **process that owns the windows**. mutter finds the windows by the caller's
  PID, which it gets from the bus, not from the program.
- Call it **before opening the first window**, so not even its first frame is shared.
- **Keep the connection open.** The request lasts while the program stays on the bus; when it
  exits or drops the connection, the request is gone.
- Read `Effective` before showing anything that must not leak. It is `false` in an X11 session.
  If the service does not exist at all, the running mutter has no patch (for example after an
  Ubuntu update): treat that as "I am not hidden".

Python (Gio), as the tests do it:

```python
from gi.repository import Gio, GLib

SERVICE = "org.gnome.Mutter.CaptureExclusion"
PATH = "/org/gnome/Mutter/CaptureExclusion"

bus = Gio.bus_get_sync(Gio.BusType.SESSION)  # keep it: the request lives with the connection


def hide_from_capture() -> bool:
    """Asks to be left out of screen sharing; returns whether that is in effect."""
    try:
        bus.call_sync(SERVICE, PATH, SERVICE, "ExcludeClient",
                      None, None, Gio.DBusCallFlags.NONE, -1, None)
        effective = bus.call_sync(
            SERVICE, PATH, "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", (SERVICE, "Effective")),
            None, Gio.DBusCallFlags.NONE, -1, None).unpack()[0]
    except GLib.Error:
        return False  # mutter without the patch
    return effective
```

Rust with `zbus` (tested with 6.8, which only has an async API):

```rust
use zbus::{Connection, Proxy};

const SERVICE: &str = "org.gnome.Mutter.CaptureExclusion";
const PATH: &str = "/org/gnome/Mutter/CaptureExclusion";

/// Asks mutter to leave this program out of screen casts. Returns the connection, which must
/// stay alive for as long as the program wants to be hidden, and whether hiding is in effect.
async fn hide_from_capture() -> zbus::Result<(Connection, bool)> {
    let connection = Connection::session().await?;
    let proxy = Proxy::new(&connection, SERVICE, PATH, SERVICE).await?;
    proxy.call_method("ExcludeClient", &()).await?;
    let effective: bool = proxy.get_property("Effective").await?;
    Ok((connection, effective))
}

// Without an async runtime of your own: zbus::block_on(hide_from_capture())
```

Node and Electron can make the same call with a D-Bus library such as `dbus-next`, from the
main process and not from a renderer. That path has not been tested here.

An X11 program can also mark a single window, with no D-Bus: set the property
`_MUTTER_EXCLUDE_FROM_CAPTURE` (type `CARDINAL`, value 1) on the window before mapping it.

Limits:

- **Screenshots** still show the window; `Effective` is about screen sharing only.
- **Flatpak and other sandboxes** reach the bus through a proxy, so the PID mutter sees may not
  be the program's. Use the extension's list or the `.desktop` key for those.
- Any program in the session can hide its **own** windows from screen sharing.

## After an Ubuntu update

An Ubuntu update that brings a new mutter replaces the patched one, and windows show up in
screen sharing again. The extension warns you at login when that happens ("Hide from Capture
está inativa"). To put the patch back:

```bash
git pull && ./install.sh
```

Then log out and in. Packages for a new mutter are built automatically, usually within a day
of Ubuntu releasing it. Until then the installer says there are none, and you can build them
yourself.

## Build the packages yourself

You need Docker. The build runs in a container and installs nothing; the first run takes
several minutes, later runs about three.

```bash
./mutter/build.sh
```

Optionally, test them in a container, without touching your system:

```bash
./tests/run.sh
```

Then `./install.sh` uses the packages you built instead of downloading. If the patch no longer
applies to a new mutter, `build.sh` stops at the `quilt push` step.

## Uninstall

This puts the stock Ubuntu mutter back and removes the extension. Log out and in afterwards.

```bash
./restore.sh
```

## How it works

mutter is what hands the screen image to a screen share. Normally it copies the image it
already painted for the monitor. With the patch, while a hidden window exists, it paints the
screen a second time just for the share, skipping the hidden windows. That second paint is the
cost, and it is only paid while someone is capturing the screen and a hidden window exists.

- [mutter/exclude-from-capture.patch](mutter/exclude-from-capture.patch): the patch. It adds a
  paint flag to Clutter, a per-window mark, the X11 property, the D-Bus service, and makes
  monitor and area screen casts skip marked windows.
- [extension/](extension/hide-from-capture@leandrodaf): the GNOME Shell extension. It decides
  which windows get the mark: the window menu item, the shortcut and the per-app rules. Its
  menu item and messages are in Portuguese.
- [install.sh](install.sh) replaces only the mutter packages already on your system and
  installs the extension for your user.
- [.github/workflows/packages.yml](.github/workflows/packages.yml) builds the packages for the
  mutter that Ubuntu ships, runs the tests and publishes them as a
  [release](https://github.com/leandrodaf/gnome-hide-from-capture/releases). It runs every
  day, so a new mutter from Ubuntu gets its packages without anyone doing anything.

The downloaded packages are checked against the checksum published with them. To also check
that they were built by that workflow from this repository, download `packages.tar.gz` from
the release and run:

```bash
gh attestation verify packages.tar.gz --repo leandrodaf/gnome-hide-from-capture
```

When you change the patch, raise the number in [mutter/REVISION](mutter/REVISION). It becomes
the `N` in the package version suffix `+hfcN`, and that is how `apt` sees the new build as an
upgrade of the installed one.

## Tests

[tests/run.sh](tests/run.sh) starts a headless GNOME Shell in a container with the packages
from `dist/`, opens windows of known colors and records the monitor through
`org.gnome.Mutter.ScreenCast` and PipeWire, the same path screen sharing uses. It then checks
which colors are in the frames. It covers every way of hiding a window, including native
Wayland programs, and reads **every** frame to make sure a hidden window is not even in the
first frame after it opens. The container has no GPU, so frames travel as memory copies.

[tests/host-run.sh](tests/host-run.sh) runs the same tests on the real machine, with the
installed mutter and the real GPU, in a second headless GNOME Shell isolated from your session
(its own home, D-Bus and PipeWire; it does not touch sound or Bluetooth, and changes none of
your settings):

```bash
./tests/host-run.sh
```

On top of the container tests it reads the screen cast as DMA-BUF, the way browsers and OBS do
on a machine with a GPU ([tests/dmabuf.py](tests/dmabuf.py)). It can also check a real program:
point `HFC_APP` at a command that starts it, and the test verifies that its windows are on
screen and not in the share ([tests/app.py](tests/app.py)):

```bash
HFC_APP=/path/to/your-app ./tests/host-run.sh
```

## Status

Tested on Ubuntu 24.04 with mutter `46.2-1ubuntu0.24.04.18` and an NVIDIA GPU (driver 595), in
the container and in the headless session described above. Both use a virtual monitor. A
session on a physical monitor, where mutter presents frames through KMS, runs the same capture
code but has not been verified yet.

## License

GPL-2.0-or-later, the license of mutter and GNOME Shell, which this work derives from. See
[LICENSE](LICENSE).
