#!/usr/bin/env bash
# Runs as root inside the test container.
set -euo pipefail

# Only the packages that are installed on a regular desktop.
dpkg -i /dist/libmutter-14-0_*.deb /dist/mutter-common_*.deb \
        /dist/mutter-common-bin_*.deb /dist/gir1.2-mutter-14_*.deb >/dev/null
echo "installed mutter $(dpkg-query -W -f='${Version}' libmutter-14-0)"

# Xwayland puts its socket here; the directory only exists on a real desktop.
mkdir -p -m 1777 /tmp/.X11-unix

# The shell expects a system bus to exist, even with nothing on it.
mkdir -p /run/dbus
dbus-daemon --system --fork

# There is no logind in the container; without this directory the shell uses
# its stand-in login manager instead of looking for one on the system bus.
rm -rf /run/systemd/seats

exec su tester -c /tests/session.sh
