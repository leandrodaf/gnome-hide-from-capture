#!/usr/bin/env bash
# Puts the stock Ubuntu mutter back and removes the extension.
set -euo pipefail

uuid="hide-from-capture@leandrodaf"

installed="$(dpkg-query -W -f='${Version}' libmutter-14-0)"

if [[ "$installed" == *+hfc* ]]; then
  # The newest mutter the Ubuntu archive offers, which may be newer than the
  # one the patched build was based on.
  stock="$(apt-cache madison libmutter-14-0 | awk '{print $3}' | grep -v '+hfc' | head -1)"
  [[ -n "$stock" ]] || { echo "no stock mutter found in the archive (apt update?)" >&2; exit 1; }

  packages=()
  while read -r package version; do
    [[ "$version" == "$installed" ]] && packages+=("${package}=${stock}")
  done < <(dpkg-query -W -f='${Package} ${Version}\n' \
             libmutter-14-0 mutter-common mutter-common-bin gir1.2-mutter-14 \
             mutter libmutter-14-dev 2>/dev/null)

  echo ">> back to mutter ${stock}"
  sudo apt-get install -y --allow-downgrades "${packages[@]}"
else
  echo ">> mutter is already the stock ${installed}"
fi

gnome-extensions disable "$uuid" 2>/dev/null || true
rm -rf "$HOME/.local/share/gnome-shell/extensions/$uuid"

echo "Done. Log out and in again."
