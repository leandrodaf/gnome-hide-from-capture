#!/usr/bin/env bash
# Started by host-run.sh with a clean environment: sets up the private home,
# D-Bus session, PipeWire and headless GNOME Shell, then runs the tests.
set -uo pipefail

work="$HFC_WORK"
root="$HFC_ROOT"
tests="$root/tests"

mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_CACHE_HOME" "$XDG_STATE_HOME"
mkdir -p -m 700 "$XDG_RUNTIME_DIR"

extensions="$XDG_DATA_HOME/gnome-shell/extensions"
mkdir -p "$extensions"
cp -r "$root/extension/hide-from-capture@leandrodaf" "$tests/test-helper@local" "$extensions/"
glib-compile-schemas "$extensions/hide-from-capture@leandrodaf/schemas"

mkdir -p "$XDG_DATA_HOME/applications"
cat > "$XDG_DATA_HOME/applications/test-cyan.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Test Cyan
Exec=true
StartupWMClass=test-cyan
X-HideFromCapture=true
DESKTOP

# The same, for a native Wayland program: matched by its application id.
cat > "$XDG_DATA_HOME/applications/test.hfc.Desktop.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Test Wayland
Exec=true
X-HideFromCapture=true
DESKTOP

# This second WirePlumber must only link the screen cast: keep it away from
# the sound cards, cameras and Bluetooth devices the real session is using.
mkdir -p "$XDG_CONFIG_HOME/wireplumber/main.lua.d" "$XDG_CONFIG_HOME/wireplumber/bluetooth.lua.d"
cat > "$XDG_CONFIG_HOME/wireplumber/main.lua.d/51-no-devices.lua" <<LUA
alsa_monitor.enabled = false
v4l2_monitor.enabled = false
libcamera_monitor.enabled = false
LUA
cat > "$XDG_CONFIG_HOME/wireplumber/bluetooth.lua.d/51-no-bluetooth.lua" <<LUA
bluez_monitor.enabled = false
bluez_midi_monitor.enabled = false
LUA

ls /tmp/.X11-unix 2>/dev/null | sort > "$work/x-before"

# The bus daemon is chatty about every service it starts: keep that in a log.
exec dbus-run-session -- bash -c '
  exec 2>&1
  work="$HFC_WORK"; tests="$HFC_ROOT/tests"

  # See fake_systemd.py: lets the shell finish setting up its X11 side.
  python3 "$tests/fake_systemd.py" &
  systemd=$!

  pipewire >"$work/pipewire.log" 2>&1 &
  pipewire=$!
  sleep 0.5
  wireplumber >"$work/wireplumber.log" 2>&1 &
  wireplumber=$!
  sleep 1

  gsettings set org.gnome.shell enabled-extensions \
    "['"'"'hide-from-capture@leandrodaf'"'"', '"'"'test-helper@local'"'"']"
  gsettings set org.gnome.shell disable-user-extensions false

  gnome-shell --headless --wayland --virtual-monitor 1280x720 >"$work/shell.log" 2>&1 &
  shell=$!

  # Wait for the shell before the rest goes away, so it removes its X sockets.
  cleanup() {
    kill $shell 2>/dev/null
    wait $shell 2>/dev/null
    kill $wireplumber $pipewire $systemd 2>/dev/null
  }
  trap cleanup EXIT

  for _ in $(seq 150); do
    gdbus introspect --session --dest org.gnome.Mutter.ScreenCast \
      --object-path /org/gnome/Mutter/ScreenCast >/dev/null 2>&1 &&
    gdbus call --session --dest org.gnome.Shell --object-path /org/gnome/Shell \
      --method org.gnome.Shell.Eval "1" 2>/dev/null | grep -q true && break
    kill -0 $shell 2>/dev/null || break
    sleep 0.2
  done

  if ! kill -0 $shell 2>/dev/null; then
    echo "gnome-shell did not stay up:"
    grep -vE "Gjs-CRITICAL|Stack trace|offending|^$" "$work/shell.log" | head -60
    exit 2
  fi

  # The X display this shell opened: the lowest one that was not there before.
  number="$(ls /tmp/.X11-unix | sort | comm -13 "$work/x-before" - | tr -d X | sort -n | head -1)"
  if [ -z "$number" ]; then echo "the shell opened no X display"; exit 2; fi
  export DISPLAY=":$number"
  export XAUTHORITY="$(ls "$XDG_RUNTIME_DIR"/.mutter-Xwaylandauth.* | head -1)"
  export WAYLAND_DISPLAY=wayland-0
  dbus-update-activation-environment DISPLAY XAUTHORITY WAYLAND_DISPLAY

  echo "mutter $(dpkg-query -W -f="\${Version}" libmutter-14-0), X display $DISPLAY"
  # Which GL driver the shell is really painting with.
  driver="$(grep -oE "libEGL_nvidia|libnvidia-egl-gbm|libnvidia-eglcore|swrast_dri|libgallium[^ ]*|llvmpipe" /proc/$shell/maps | sort -u | tr "\n" " ")"
  echo "GL libraries loaded by the shell: ${driver:-none found}"

  code=0
  if [ -n "${HFC_CMD:-}" ]; then
    bash -c "$HFC_CMD" || code=$?
  else
    if [ -x "$HFC_DMABUF_GRAB" ]; then
      echo; echo "=== screen cast read as DMA-BUF (dmabuf.py) ==="
      python3 "$tests/dmabuf.py" || code=1
    fi
    if [ -n "${HFC_APP:-}" ]; then
      echo; echo "=== a real program (app.py) ==="
      python3 "$tests/app.py" -- $HFC_APP || code=1
    fi
    echo; echo "=== native Wayland programs, frame by frame (wayland.py) ==="
    python3 "$tests/wayland.py" || code=1
    echo; echo "=== the whole battery (e2e.py) ==="
    python3 "$tests/e2e.py" || code=1
  fi

  echo
  echo "--- shell log: errors and extension lines ---"
  grep -iE "JS ERROR|hide-from-capture|exclude_from_capture|CRITICAL|assertion" "$work/shell.log" | head -30

  exit $code
' 2>"$work/session.log"
