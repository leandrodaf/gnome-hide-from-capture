#!/usr/bin/env bash
# The same end-to-end test, on this machine instead of a container: a second,
# headless GNOME Shell that uses the mutter installed here and the real GPU.
#
# It is isolated from the running desktop: its own home, runtime directory,
# D-Bus session and PipeWire, with no access to sound or Bluetooth devices.
# Nothing in the real session or its settings is changed.
#
#   ./host-run.sh                 the test battery
#   HFC_APP=/path/to/app ./host-run.sh
#                                 also starts that program and checks that
#                                 its windows are on screen but not captured
#                                 (see app-anno-copiloto.sh for an example)
#   HFC_CMD='...' ./host-run.sh   runs that command in the test session instead
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
build="$root/build"
mkdir -p "$build"

work="${HFC_WORK:-$(mktemp -d /tmp/hfc-host.XXXXXX)}"
mkdir -p "$work"
echo "work directory: $work"

# Python modules of the test that a desktop usually lacks: unpacked from the
# Ubuntu packages into build/, nothing is installed.
pydeps="$build/pydeps"
if ! python3 -c 'import Xlib' 2>/dev/null && [[ ! -d "$pydeps/usr" ]]; then
  echo ">> fetching python3-xlib and python3-gst-1.0 into build/pydeps"
  mkdir -p "$pydeps/debs"
  (cd "$pydeps/debs" && apt-get download python3-xlib python3-gst-1.0 >/dev/null)
  for deb in "$pydeps"/debs/*.deb; do dpkg-deb -x "$deb" "$pydeps"; done
fi

# The DMA-BUF reader: built here when the headers are installed, else in the
# container image mutter/build.sh made.
grab="$build/dmabuf_grab"
libraries="libpipewire-0.3 egl glesv2 gbm libdrm"
compile='gcc -O2 -Wall -o "$1" "$2" $(pkg-config --cflags --libs '"$libraries"')'
if [[ ! -x "$grab" || "$here/dmabuf_grab.c" -nt "$grab" ]]; then
  if pkg-config --exists $libraries 2>/dev/null; then
    bash -c "$compile" _ "$grab" "$here/dmabuf_grab.c"
  elif docker image inspect gnome-hide-from-capture-build:noble >/dev/null 2>&1; then
    docker run --rm -v "$here":/src:ro -v "$build":/out \
      gnome-hide-from-capture-build:noble \
      bash -c "$compile"' && chown '"$(id -u):$(id -g)"' "$1"' _ /out/dmabuf_grab /src/dmabuf_grab.c
  else
    echo ">> no way to build dmabuf_grab here: the DMA-BUF test is skipped"
  fi
fi

exec env -i \
  PATH="/usr/local/bin:/usr/bin:/bin" \
  USER="$USER" LOGNAME="$USER" \
  LANG=C.UTF-8 \
  HOME="$work/home" \
  XDG_CONFIG_HOME="$work/home/.config" \
  XDG_DATA_HOME="$work/home/.local/share" \
  XDG_CACHE_HOME="$work/home/.cache" \
  XDG_STATE_HOME="$work/home/.local/state" \
  XDG_RUNTIME_DIR="$work/run" \
  XDG_SESSION_TYPE=wayland \
  PYTHONPATH="$pydeps/usr/lib/python3/dist-packages" \
  HFC_DMABUF_GRAB="$grab" \
  HFC_WORK="$work" \
  HFC_ROOT="$root" \
  HFC_APP="${HFC_APP:-}" \
  HFC_CMD="${HFC_CMD:-}" \
  MUTTER_DEBUG="${MUTTER_DEBUG:-}" \
  "$here/host-session.sh"
