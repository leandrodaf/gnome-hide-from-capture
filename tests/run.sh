#!/usr/bin/env bash
# End-to-end test: installs the patched mutter packages from ../dist in a
# throwaway container, starts a headless GNOME Shell with the extension and
# checks, on a real screen cast, that marked windows are left out.
#
# Nothing on this machine is changed.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
image="gnome-hide-from-capture-test:noble"

ls "$root"/dist/libmutter-14-0_*.deb >/dev/null 2>&1 || {
  echo "no packages in dist/: run mutter/build.sh first" >&2
  exit 1
}

docker build -q -t "$image" "$here" >/dev/null

docker run --rm \
  -v "$root/dist":/dist:ro \
  -v "$here":/tests:ro \
  -v "$root/extension":/extension:ro \
  "$image" /tests/in-container.sh
