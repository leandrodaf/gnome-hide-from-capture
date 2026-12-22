# End-to-end test environment: a headless GNOME Shell with PipeWire, where the
# patched mutter packages get installed and a real screen cast is recorded.
FROM ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      gnome-shell gnome-shell-common gnome-shell-extension-prefs xwayland mutter-common-bin \
      pipewire wireplumber \
      gstreamer1.0-pipewire gstreamer1.0-plugins-base gstreamer1.0-plugins-good \
      python3 python3-gi python3-gst-1.0 python3-xlib \
      gir1.2-gstreamer-1.0 gir1.2-gst-plugins-base-1.0 \
      x11-utils dbus dbus-user-session dconf-service libglib2.0-bin \
      libgl1-mesa-dri libegl1 libgles2 adwaita-icon-theme \
 && useradd -m tester
