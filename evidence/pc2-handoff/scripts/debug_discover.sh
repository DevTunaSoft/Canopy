#!/usr/bin/env bash
set -u
NM='NOT_MEASURED'
discover() {
  for p in /proc/[0-9]*; do
    [ -r "$p/cmdline" ] || continue
    pid=${p##*/}
    argv0=$(tr '\0' '\n' < "$p/cmdline" 2>/dev/null | head -n 1)
    base=${argv0##*/}
    case "$base" in
      startplasma-x11|kwin_x11|plasmashell) printf '%s shell %s\n' "$pid" "$base" ;;
      canopy-classic*)                      printf '%s canopy %s\n' "$pid" "$base" ;;
    esac
  done
}
echo "=== discover output ==="
discover | head -10
echo "=== count ==="
discover | wc -l
echo "=== cmdline sample ==="
head -c 80 /proc/2626/cmdline | od -c | head -3
