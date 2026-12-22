#!/usr/bin/env bash
# Runs as the test user: a private D-Bus session with PipeWire and a headless
# GNOME Shell, then the test itself.
set -uo pipefail

export XDG_RUNTIME_DIR=/tmp/runtime-tester
mkdir -p -m 700 "$XDG_RUNTIME_DIR"
export XDG_SESSION_TYPE=wayland
export LIBGL_ALWAYS_SOFTWARE=1

extensions="$HOME/.local/share/gnome-shell/extensions"
mkdir -p "$extensions"
cp -r /extension/hide-from-capture@leandrodaf /tests/test-helper@local "$extensions/"
glib-compile-schemas "$extensions/hide-from-capture@leandrodaf/schemas"

# An app that asks to be hidden through its .desktop file.
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/test-cyan.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Test Cyan
Exec=true
StartupWMClass=test-cyan
X-HideFromCapture=true
DESKTOP

# The same, for a native Wayland program: matched by its application id.
cat > "$HOME/.local/share/applications/test.hfc.Desktop.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Test Wayland
Exec=true
X-HideFromCapture=true
DESKTOP

exec dbus-run-session -- bash -c '
  pipewire >/tmp/pipewire.log 2>&1 &
  sleep 0.5
  wireplumber >/tmp/wireplumber.log 2>&1 &
  sleep 1

  gsettings set org.gnome.shell enabled-extensions \
    "['"'"'hide-from-capture@leandrodaf'"'"', '"'"'test-helper@local'"'"']"
  gsettings set org.gnome.shell disable-user-extensions false

  gnome-shell --headless --wayland --virtual-monitor 1280x720 >/tmp/shell.log 2>&1 &
  shell=$!

  for _ in $(seq 100); do
    gdbus introspect --session --dest org.gnome.Mutter.ScreenCast \
      --object-path /org/gnome/Mutter/ScreenCast >/dev/null 2>&1 &&
    gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell \
      --method org.gnome.Shell.Eval "1" 2>/dev/null | grep -q true && break
    kill -0 $shell 2>/dev/null || break
    sleep 0.2
  done

  if ! kill -0 $shell 2>/dev/null; then
    echo "gnome-shell did not stay up:"; grep -vE "Gjs-CRITICAL|Stack trace|offending|^$" /tmp/shell.log | head -60; exit 2
  fi

  # X11 clients reach Xwayland through the socket and cookie mutter set up.
  export DISPLAY=":$(ls /tmp/.X11-unix | head -1 | tr -d X)"
  export XAUTHORITY="$(ls "$XDG_RUNTIME_DIR"/.mutter-Xwaylandauth.* | head -1)"

  # Programs started through D-Bus (the preferences window) need the displays.
  dbus-update-activation-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY=wayland-0

  code=0
  echo "=== native Wayland programs, frame by frame (wayland.py) ==="
  python3 /tests/wayland.py || code=1
  echo; echo "=== the whole battery (e2e.py) ==="
  python3 /tests/e2e.py || code=1

  echo
  echo "--- shell log: errors and extension lines ---"
  grep -iE "JS ERROR|hide-from-capture|exclude_from_capture|CRITICAL|assertion" /tmp/shell.log | head -30
  [ $code -ne 0 ] && { echo "--- session log: preferences ---"; grep -iE "prefs|Extensions|Adw|Gtk" /tmp/shell.log /tmp/session.log 2>/dev/null | tail -20; }

  kill $shell 2>/dev/null
  exit $code
'
