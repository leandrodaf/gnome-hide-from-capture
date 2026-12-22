#!/usr/bin/env bash
# Runs inside the build container: fetches the Ubuntu source of mutter at
# $VERSION, adds the exclude-from-capture patch and builds the packages
# into /out.
set -euo pipefail

: "${VERSION:?VERSION is required}"
: "${HOST_UID:?}" "${HOST_GID:?}"

export DEBFULLNAME="gnome-hide-from-capture"
export DEBEMAIL="local@localhost"
export QUILT_PATCHES=debian/patches

mkdir -p /build
cd /build

apt-get update -qq
apt-get source "mutter=${VERSION}"
cd mutter-*/

cp /src/exclude-from-capture.patch debian/patches/
echo "exclude-from-capture.patch" >> debian/patches/series
quilt push -a

# "+hfcN" sorts above the Ubuntu build it is based on and below the next one,
# so a regular Ubuntu update of mutter replaces this build. N is the revision
# of the patch (mutter/REVISION): raise it when the patch changes, or apt
# will not see the new build as an upgrade over the installed one.
revision="$(tr -d '[:space:]' < /src/REVISION)"
dch --newversion "${VERSION}+hfc${revision}" --distribution noble \
    --force-distribution \
    "Add windows excluded from capture (exclude-from-capture.patch)."

# The patch adds a few exported functions, and the packaging is set to fail on
# any symbol it does not know. Keep failing only when a symbol goes missing.
sed -i 's/^export DPKG_GENSYMBOLS_CHECK_LEVEL = 4$/export DPKG_GENSYMBOLS_CHECK_LEVEL = 1/' debian/rules
grep -q '^export DPKG_GENSYMBOLS_CHECK_LEVEL = 1$' debian/rules

DEB_BUILD_OPTIONS="nocheck parallel=$(nproc)" dpkg-buildpackage -b -uc -us

rm -f /out/*.deb /out/*.ddeb
cp /build/*.deb /out/
dpkg-parsechangelog -S Version > /out/VERSION
chown -R "${HOST_UID}:${HOST_GID}" /out
