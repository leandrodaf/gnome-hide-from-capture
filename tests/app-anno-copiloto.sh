#!/usr/bin/env bash
# For HFC_APP: starts the anno-copiloto chat inside the test session, placed
# where the small test monitor can show it.
#
#   HFC_APP="$PWD/app-anno-copiloto.sh" ./host-run.sh
set -euo pipefail

binary="${ANNO_COPILOTO:-/home/$USER/dev/anno-copiloto/target/release/anno-copiloto}"

mkdir -p "$XDG_CONFIG_HOME/anno-copiloto"
printf 'x = 100\ny = 60\nwidth = 540\nheight = 600\n' \
  > "$XDG_CONFIG_HOME/anno-copiloto/config.toml"

exec "$binary"
