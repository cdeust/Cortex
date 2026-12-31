#!/bin/bash
# First process of a run of the arm `cortex`: cortex_start.sh CLAUDE...
# One enclosure, two sides. The memory side has the installed product, a copy of
# its filled store and a loopback of its own, no other network, no credential.
# The client side is the arm `git` plus the plugin's manifest, skills and commands:
# not its source, which is later than the cut and holds the fixes.
set -eu
at=/private/cortex

if [ "$1" = --memory-side ]; then
  mount -t tmpfs none /home/claude
  mount -t tmpfs none "$at/run"
  mkdir "$at"/run/{upper,work}
  chown --reference="$at/home" "$at/run/upper"
  mount -t overlay overlay -o "lowerdir=$at/home,upperdir=$at/run/upper,workdir=$at/run/work" /home/agent
  mount --bind "$at/release" /opt/cortex-release
  python3 -I - << 'UP'
import fcntl, socket, struct
SIOCGIFFLAGS, SIOCSIFFLAGS, IFF_UP = 0x8913, 0x8914, 1  # source: netdevice(7)
with socket.socket() as any_socket:
    asked = struct.pack("16sh14x", b"lo", 0)
    flags = struct.unpack("16sh14x", fcntl.ioctl(any_socket, SIOCGIFFLAGS, asked))[1]
    fcntl.ioctl(any_socket, SIOCSIFFLAGS, struct.pack("16sh14x", b"lo", flags | IFF_UP))
UP
  echo $$ > "$at/side.pid"
  exec sleep infinity
fi

mkdir -p "$at"/{run,after} /home/agent/.claude/plugins
cp "$at"/home/.claude/plugins/*.json /home/agent/.claude/plugins/
unshare --net --mount "$0" --memory-side &
until [ -s "$at/side.pid" ]; do
  kill -0 $! || exit 1 # the memory side ended: its error is above
  sleep 0.1
done
export CLAUDE_PLUGIN_ROOT=/opt/cortex-release
export CLAUDE_PLUGIN_DATA=/home/agent/.claude/plugins/data/hypermnesia-mcp-cortex-plugins
"$at/enter.sh" "python3 $at/check.py" > "$at/served.json"
unset CLAUDE_PLUGIN_ROOT CLAUDE_PLUGIN_DATA

code=0
"$@" || code=$?
nsenter --target "$(cat "$at/side.pid")" --mount -- bash -c \
  "cd /home/agent/.claude/methodology && cp *.log managed-pg/*.log $at/after/
   tail -n +\$((\$(wc -l < $at/home/.claude/methodology/telemetry.jsonl) + 1)) telemetry.jsonl \
     > $at/after/telemetry.jsonl" 2>> "$at/errors.log" || true
exit $code
