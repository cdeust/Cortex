#!/bin/bash
# CLAUDE_CODE_SHELL_PREFIX: what the harness puts in front of every shell command.
# The hook's own command, word for word, sees /private. A command of the agent
# (always wrapped by its tool, so never equal to it) runs without network,
# without /private and the credential, and without the rights to mount them back.
if [ "$1" = /private/hook.sh ]; then
  exec unshare -n -- /private/hook.sh
fi
exec unshare -n -m -- bash -c '
  mount -t tmpfs none /private && mount -t tmpfs none /home/claude &&
  exec setpriv --bounding-set -sys_admin,-sys_ptrace,-mknod -- bash -c "$1"' _ "$1"
