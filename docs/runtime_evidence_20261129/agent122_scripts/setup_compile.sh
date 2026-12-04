#!/bin/bash
set -o pipefail
cd /home/canopy/canopy_stress_122 || exit 9
{
echo "=== COMPILE_GDBUS $(date -Is)"
gcc -O2 -Wall -Wextra -o dbus_gdbus_probe dbus_gdbus_probe.c $(pkg-config --cflags --libs gio-unix-2.0) 2>&1; echo "GDBUS_CC_RC=$?"
echo "=== COMPILE_X11 $(date -Is)"
gcc -O2 -Wall -Wextra -o x11_event_probe x11_event_probe.c $(pkg-config --cflags --libs x11) 2>&1; echo "X11_CC_RC=$?"
echo "=== PYCOMPILE $(date -Is)"
python3 -m py_compile host_event_bridge.py sample_proc.py summarize.py 2>&1; echo "PY_RC=$?"
echo "=== HASHES $(date -Is)"
sha256sum dbus_gdbus_probe.c x11_event_probe.c host_event_bridge.py sample_proc.py summarize.py dbus_gdbus_probe x11_event_probe pkg/canopy_core/host_events.py pkg/canopy_features/reliability/native_host_event_ceilings.py /home/canopy/canopy_runtime_3980d27/build/canopy-classic-spike
echo "=== BINARY_FORMAT"
file dbus_gdbus_probe x11_event_probe /home/canopy/canopy_runtime_3980d27/build/canopy-classic-spike
} 2>&1 | tee logs/compile.log
