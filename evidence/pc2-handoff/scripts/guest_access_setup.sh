#!/usr/bin/env bash
set -euo pipefail
mkdir -p ~/.ssh
printf '%s\n' 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIL30d0Xa7ZKTXWZ0ah+r1WJYDRCe4ZNXfuQkaAhl5Brt cdx-plasma6-buildhost' > ~/.ssh/authorized_keys
chmod 700 ~/.ssh
chmod 600 ~/.ssh/authorized_keys
echo "USER=$(whoami)"
echo "HOSTFP=$(ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub | awk '{print $2}')"
echo "OS=$(. /etc/os-release; echo $PRETTY_NAME)"
echo "ROOT=$(findmnt -no SOURCE /)"
echo "ACCESS_SETUP_OK"
