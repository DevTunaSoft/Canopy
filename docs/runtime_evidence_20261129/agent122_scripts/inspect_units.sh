#!/bin/bash
echo "=== KWIN_INTROSPECT_RAW"
timeout 10 gdbus introspect --session --dest org.kde.KWin --object-path /KWin 2>&1 | head -60
echo "=== SS_INTROSPECT_RAW"
timeout 10 gdbus introspect --session --dest org.freedesktop.ScreenSaver --object-path /ScreenSaver 2>&1 | head -60
echo "=== UNIT_CAT"
systemctl --user cat plasma-plasmashell.service plasma-kwin_x11.service 2>&1 | grep -E 'ExecStart|Restart|Description|\[Service\]|\[Unit\]' | head -40
