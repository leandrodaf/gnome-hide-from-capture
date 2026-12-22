#!/usr/bin/env python3
"""Stand-in for the systemd user manager on the private test bus.

On a real machine GNOME Shell sees that it runs under systemd and, before it
lets X11 programs connect, asks the user manager to start the X11 services of
the session. The private bus of the test has no user manager, so this answers
those calls and reports every job as done; nothing is actually started.
"""

from gi.repository import Gio, GLib

INTERFACE = """
<node>
  <interface name="org.freedesktop.systemd1.Manager">
    <method name="StartUnit">
      <arg type="s" direction="in"/><arg type="s" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
    <method name="StopUnit">
      <arg type="s" direction="in"/><arg type="s" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
    <method name="GetUnit">
      <arg type="s" direction="in"/>
      <arg type="o" direction="out"/>
    </method>
    <signal name="JobRemoved">
      <arg type="u"/><arg type="o"/><arg type="s"/><arg type="s"/>
    </signal>
  </interface>
</node>
"""

PATH = "/org/freedesktop/systemd1"
jobs = 0


def on_call(connection, sender, path, interface, method, parameters, invocation):
    global jobs
    if method == "GetUnit":
        invocation.return_dbus_error(
            "org.freedesktop.systemd1.NoSuchUnit", "no units in the test")
        return

    unit = parameters.unpack()[0]
    jobs += 1
    number, job = jobs, f"{PATH}/job/{jobs}"
    invocation.return_value(GLib.Variant("(o)", (job,)))

    def done():
        connection.emit_signal(
            None, PATH, "org.freedesktop.systemd1.Manager", "JobRemoved",
            GLib.Variant("(uoss)", (number, job, unit, "done")))
        return GLib.SOURCE_REMOVE

    GLib.timeout_add(50, done)


def on_bus(connection, name):
    node = Gio.DBusNodeInfo.new_for_xml(INTERFACE)
    connection.register_object(PATH, node.interfaces[0], on_call, None, None)


Gio.bus_own_name(Gio.BusType.SESSION, "org.freedesktop.systemd1",
                 Gio.BusNameOwnerFlags.NONE, on_bus, None, None)
GLib.MainLoop().run()
