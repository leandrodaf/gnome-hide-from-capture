#!/usr/bin/env bash
# Installs the patched mutter packages and the shell extension.
#
# The packages are the ones mutter/build.sh left in dist/, when they match
# this system; otherwise they are downloaded from the project's releases.
# Only the mutter packages already on this system are replaced. The change
# takes effect on the next login. To go back: ./restore.sh
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
uuid="hide-from-capture@leandrodaf"
releases="${HFC_RELEASES:-https://github.com/leandrodaf/gnome-hide-from-capture/releases/download}"

installed="$(dpkg-query -W -f='${Version}' libmutter-14-0 2>/dev/null)" || {
  echo "libmutter-14-0 is not installed: this needs Ubuntu 24.04 with GNOME." >&2
  exit 1
}
base="${installed%+hfc*}"
version="${base}+hfc$(tr -d '[:space:]' < "$root/mutter/REVISION")"

fetch() { # fetch <url> <file>
  if command -v curl >/dev/null; then
    curl -fsSL -o "$2" "$1"
  elif command -v wget >/dev/null; then
    wget -q -O "$2" "$1"
  else
    echo "curl or wget is needed to download the packages" >&2
    exit 1
  fi
}

if [[ "$(cat "$root/dist/VERSION" 2>/dev/null)" == "$version" ]]; then
  packages="$root/dist"
  echo ">> using the packages built in dist/"
else
  packages="$root/dist/release"
  if [[ "$(cat "$packages/VERSION" 2>/dev/null)" != "$version" ]]; then
    # A release tag cannot hold every character of a Debian version.
    tag="$(printf '%s' "$version" | tr '+~:' '-..')"
    echo ">> downloading the packages for mutter ${version}"
    tmp="$(mktemp -d)"
    trap 'rm -rf "$tmp"' EXIT
    if ! fetch "$releases/$tag/packages.tar.gz" "$tmp/packages.tar.gz" ||
       ! fetch "$releases/$tag/SHA256SUMS" "$tmp/SHA256SUMS"; then
      cat >&2 <<EOF
There are no ready-made packages for mutter ${base} (release ${tag}).
 - If this system is not up to date, run "sudo apt update && sudo apt upgrade" and retry.
 - Packages for a mutter that Ubuntu has just released can take a day to appear.
 - Or build them here with ./mutter/build.sh (needs Docker) and run this again.
EOF
      exit 1
    fi
    (cd "$tmp" && sha256sum --quiet -c SHA256SUMS) || {
      echo "the downloaded packages do not match their checksum" >&2
      exit 1
    }
    rm -rf "$packages"
    mkdir -p "$packages"
    tar -xzf "$tmp/packages.tar.gz" -C "$packages" --no-same-owner
  fi
fi

debs=()
for deb in "$packages"/*.deb; do
  package="$(dpkg-deb -f "$deb" Package)"
  if dpkg-query -W -f='${Status}' "$package" 2>/dev/null | grep -q "install ok installed"; then
    debs+=("$deb")
  fi
done

echo ">> installing mutter ${version}:"
printf '   %s\n' "${debs[@]##*/}"
sudo apt-get install -y --allow-downgrades "${debs[@]}"

echo ">> installing the extension ${uuid}"
target="$HOME/.local/share/gnome-shell/extensions/$uuid"
rm -rf "$target"
mkdir -p "$(dirname "$target")"
cp -r "$root/extension/$uuid" "$target"
glib-compile-schemas "$target/schemas"

# The shell only finds a new extension when it starts, so enable it in the
# settings directly; "gnome-extensions enable" would not know it yet.
enabled="$(gsettings get org.gnome.shell enabled-extensions)"
if [[ "$enabled" != *"$uuid"* ]]; then
  if [[ "$enabled" == "@as []" || "$enabled" == "[]" ]]; then
    gsettings set org.gnome.shell enabled-extensions "['$uuid']"
  else
    gsettings set org.gnome.shell enabled-extensions "${enabled%]}, '$uuid']"
  fi
fi

echo
echo "Done. Log out and choose \"Ubuntu on Wayland\" at the login screen."
