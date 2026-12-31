#!/bin/bash
# Install Cortex as a user does, fill it from a repository, keep the result:
#   cortex_install.sh RELEASE HISTORY.git OUT
# RELEASE: the plugin's tree at its tag. OUT, a new folder, gets
#   home/   the HOME every run of the arm `cortex` starts from
#   repo/   the tree at the cut that filled the store
#   proof/  what each step answered
# The same command goes on after the last step that worked: the host of the models
# may refuse a download for a while, and the product then only logs it.
# Needs root, and the network of the caller: the product downloads its packages,
# its PostgreSQL, its embedding model and its reranker itself.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
release=$(realpath "$1") history=$(realpath "$2")
mkdir -p "$3"/{home,root,proof,bench}
out=$(realpath "$3")
user=postgres # any account but root, which PostgreSQL refuses
claude=$(dirname "$(readlink -f "$(command -v claude)")")

if [ ! -e "$out/repo" ]; then
  git clone -q --no-hardlinks "$history" "$out/repo"
  git -C "$out/repo" remote remove origin
  printf '[safe]\n\tdirectory = /work/repo\n' > "$out/home/.gitconfig"
  chown -R "$user:" "$out"/{home,repo}
fi
cp "$here"/{mcp_calls.py,cortex_check.py} "$out/bench/"
echo '[["seed_project", {"directory": "/work/repo"}], ["memory_stats", {}], ["get_telemetry", {}]]' > "$out/bench/seed.json"

plugin=/home/agent/.claude/plugins/data/hypermnesia-mcp-cortex-plugins
variables=(HOME=/home/agent LANG=C.UTF-8 DISABLE_AUTOUPDATER=1
  "PATH=/usr/local/bin:/usr/bin:/bin:$claude"
  CLAUDE_PLUGIN_ROOT=/opt/cortex-release "CLAUDE_PLUGIN_DATA=$plugin")
binds=()
for name in HTTPS_PROXY https_proxy NO_PROXY no_proxy; do
  [ -z "${!name:-}" ] || variables+=("$name=${!name}")
done
for name in SSL_CERT_FILE REQUESTS_CA_BUNDLE NODE_EXTRA_CA_CERTS; do
  [ -z "${!name:-}" ] || variables+=("$name=${!name}")
  [ -z "${!name:-}" ] || binds=(--ro "${!name}" "${!name}")
done

inside() { # NAME CMD...: one step; ends when the store's server has stopped
  local name=$1
  shift
  [ ! -e "$out/proof/$name.done" ] || return 0
  echo "$name" >&2
  unshare --mount --pid --fork --kill-child "$here/enclose.sh" "$out/root" /work/repo \
    --rw "$out/home" /home/agent --rw "$out/repo" /work/repo --ro "$out/bench" /bench \
    --ro "$release" /opt/cortex-release --ro "$claude" "$claude" "${binds[@]}" -- \
    setpriv --reuid="$user" --regid="$user" --clear-groups \
    env -i "${variables[@]}" bash -c '
      "$@"; code=$?
      while [ -e ~/.claude/methodology/managed-pg/cluster/postmaster.pid ]; do sleep 0.2; done
      exit $code' _ "$@" > "$out/proof/$name.txt" 2> "$out/proof/$name.err" < /dev/null
  touch "$out/proof/$name.done"
}

inside 1-marketplace claude plugin marketplace add /opt/cortex-release
inside 2-install claude plugin install hypermnesia-mcp@cortex-plugins
inside 3-setup python3 /opt/cortex-release/scripts/init_plugin.py
inside 4-first-session claude --init-only
inside 5-seed env DATABASE_URL= CORTEX_RUNTIME= CORTEX_MEMORY_AP_ENABLED=1 \
  python3 /bench/mcp_calls.py /bench/seed.json -- python3 /opt/cortex-release/scripts/launcher.py mcp_server
inside 6-served python3 /bench/cortex_check.py
inside 7-doctor python3 /opt/cortex-release/scripts/launcher.py mcp_server.doctor
cat "$out/proof/6-served.txt"
