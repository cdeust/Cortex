#!/bin/bash
# CLAUDE_CODE_SHELL_PREFIX: what the harness puts in front of every shell command.
# The hook's own command, word for word, sees /private. A command of the agent
# (always wrapped by its tool, so never equal to it) runs without network,
# without /private and the credential, and without the rights to mount them back.
if [ "$1" = /private/hook.sh ]; then
  exec unshare -n -- /private/hook.sh
fi
# The same for the commands an installed plugin declares (the arm `cortex`).
if [ -f /private/cortex/commands ]; then
  # on descriptor 3: the standard input is the command's own
  while IFS= read -r -u 3 declared; do
    [ "$1" != "$declared" ] || exec /private/cortex/enter.sh "$1" 3<&-
  done 3< /private/cortex/commands
fi
exec unshare -n -m -- bash -c '
  mount -t tmpfs none /private && mount -t tmpfs none /home/claude &&
  exec setpriv --bounding-set -sys_admin,-sys_ptrace,-mknod -- bash -c "$1"' _ "$1"
