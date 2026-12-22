#!/usr/bin/env bash
# Builds the Ubuntu mutter packages with the exclude-from-capture patch.
#
#   ./build.sh            builds for the mutter version installed now
#   ./build.sh <version>  builds for a given Ubuntu version of mutter
#
# The packages end up in ../dist. Nothing is installed.
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
root="$(dirname "$here")"
image="gnome-hide-from-capture-build:noble"

version="${1:-}"
if [[ -z "$version" ]]; then
  version="$(dpkg-query -W -f='${Version}' libmutter-14-0)"
  # When the patched build is the one installed, build for its Ubuntu base.
  version="${version%+hfc*}"
fi

echo ">> building mutter ${version} with exclude-from-capture.patch"

docker build -t "$image" "$here"

mkdir -p "$root/dist"
docker run --rm \
  -v "$here":/src:ro \
  -v "$root/dist":/out \
  -e VERSION="$version" \
  -e HOST_UID="$(id -u)" \
  -e HOST_GID="$(id -g)" \
  "$image" /src/container-build.sh

echo ">> done: $(cat "$root/dist/VERSION")"
ls -1 "$root/dist"/*.deb
