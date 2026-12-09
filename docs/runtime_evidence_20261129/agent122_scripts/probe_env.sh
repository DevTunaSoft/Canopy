#!/bin/bash
echo TOOLS
for t in gcc pkg-config dbus-send dbus-monitor xdotool scrot xrandr wmctrl pidstat python3 gdbus; do command -v "$t" || echo "MISSING_$t"; done
echo LIBS
for p in dbus-1 x11 glib-2.0 gio-unix-2.0; do printf '%s=' "$p"; pkg-config --modversion "$p" 2>/dev/null || echo NO_PC; done
echo HDR
ls -d /usr/include/dbus-1.0 /usr/include/X11 /usr/include/glib-2.0 2>&1
echo SO
ls /usr/lib/x86_64-linux-gnu/libdbus-1.so* /usr/lib/x86_64-linux-gnu/libX11.so* 2>&1 | head -10
echo BUS
printf 'DBUS_SESSION_BUS_ADDRESS=%s\n' "$DBUS_SESSION_BUS_ADDRESS"
ls -l /run/user/1000/bus 2>&1
echo GI
python3 -c 'import gi; print(gi.__version__)' 2>&1
echo SESSION_ENVS
for p in $(pgrep -x kwin_x11 | head -1) $(pgrep -x plasmashell | head -1); do echo PID=$p; tr '\0' '\n' < /proc/$p/environ | grep -E '^(DISPLAY|XAUTHORITY|DBUS_SESSION_BUS_ADDRESS|XDG_RUNTIME_DIR)=' || true; done
