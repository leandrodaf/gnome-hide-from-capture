#!/usr/bin/env bash
# Installs the patched mutter packages from dist/ and the shell extension.
#
# Only the mutter packages already on this system are replaced. The change
# takes effect on the next login. To go back: ./restore.sh
set -euo pipefail

root="$(cd "$(dirname "$0")" && pwd)"
uuid="hide-from-capture@leandrodaf"

[[ -f "$root/dist/VERSION" ]] || { echo "nothing in dist/: run mutter/build.sh first" >&2; exit 1; }
version="$(cat "$root/dist/VERSION")"

installed="$(dpkg-query -W -f='${Version}' libmutter-14-0)"
if [[ "${installed%+hfc*}" != "${version%+hfc*}" ]]; then
  echo "dist/ was built for mutter ${version%+hfc*}, but ${installed} is installed." >&2
  echo "Run mutter/build.sh again and retry." >&2
  exit 1
fi

debs=()
for deb in "$root"/dist/*.deb; do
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
