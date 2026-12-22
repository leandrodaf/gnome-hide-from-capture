# Build environment for the Ubuntu 24.04 mutter package.
# The build dependencies live in this image so that rebuilding after an
# Ubuntu update only costs the compile itself.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN sed -i 's/^Types: deb$/Types: deb deb-src/' /etc/apt/sources.list.d/ubuntu.sources \
 && apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential devscripts fakeroot quilt ca-certificates \
 && apt-get build-dep -y mutter
