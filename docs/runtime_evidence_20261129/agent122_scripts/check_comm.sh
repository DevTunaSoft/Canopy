echo APP_COMM=$(cat /proc/151263/comm)
tr '\0' ' ' < /proc/151263/cmdline; echo
echo KWIN_COMM=$(cat /proc/113506/comm)
echo PLASMA_COMM=$(cat /proc/113528/comm)
