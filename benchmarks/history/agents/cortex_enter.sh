#!/bin/bash
# cortex_enter.sh COMMAND: run one command of the plugin on the memory side, as the
# user who installed it. The variables of the workspace's own tests are taken
# away: some of them would choose another store. What it says of itself is kept.
at=/private/cortex
without=()
while read -r name; do without+=(-u "$name"); done < "$at/unset"
printf '%s\n' "$1" >> "$at/fired.log"
exec nsenter --target "$(cat "$at/side.pid")" --net --mount --wdns="$PWD" -- \
  setpriv --reuid="$(stat -c %u "$at/home")" --regid="$(stat -c %g "$at/home")" --clear-groups \
  env "${without[@]}" PATH=/usr/local/bin:/usr/bin:/bin bash -c "$1" \
  2> >(tee -a "$at/errors.log" >&2)
