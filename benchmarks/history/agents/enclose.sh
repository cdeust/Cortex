#!/bin/bash
# Run a command in a file system that holds only what is listed:
#   unshare -m -p -f enclose.sh MOUNT_POINT CWD [--ro SRC DST | --rw SRC DST]... -- CMD...
# A white list, not a set of covers: the old root is detached before CMD starts,
# so no unmount and no /proc entry of another process leads back to it.
set -eu
new=$1 cwd=$2
shift 2
mount -t tmpfs -o mode=755 none "$new"
mkdir -p "$new"/{dev/shm,proc,tmp,old,home/agent,home/claude,private}
chmod 1777 "$new/tmp" "$new/dev/shm"

attach() { # flag source target
  local at="$new$3"
  if [ -d "$2" ]; then mkdir -p "$at"; else mkdir -p "$(dirname "$at")"; touch "$at"; fi
  mount --bind "$2" "$at"
  [ "$1" = --rw ] || mount -o remount,bind,ro "$at"
}

for name in bin sbin lib lib64; do ln -s "usr/$name" "$new/$name"; done
for path in /usr /etc; do attach --ro "$path" "$path"; done
for name in null zero full random urandom; do attach --rw "/dev/$name" "/dev/$name"; done
ln -s /proc/self/fd "$new/dev/fd"

while [ "$1" != -- ]; do attach "$1" "$2" "$3"; shift 3; done
shift
mount -t proc proc "$new/proc"
cd "$new"
pivot_root . old
umount -l /old && rmdir /old
cd "$cwd"
exec "$@"
