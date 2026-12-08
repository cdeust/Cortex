# Intel macOS deprecation and migration

## What changes

New installations on an Intel Mac (Darwin x86_64) are not recommended. This
notice does not block existing installs, updates or reinstalls, retract releases,
or set a removal date. It does not change Windows x86_64, Linux x86_64, or
Apple Silicon. Older macOS versions on Apple Silicon have separate wheel
constraints; this is not a change to that tier. The ordinary `cortex-doctor`
report shows the migration notice on native Intel macOS. This is advisory and
does not change check results or machine-readable reports.

On a Mac, check **About This Mac**. If it says Apple M-series but Cortex's host or
its Python reports x86_64, it is running under Rosetta. Switch the host and its
Python to native arm64 on the same machine before considering a data migration.
To check the interpreter actually used to launch Cortex:

```bash
python3 -c 'import platform; print(platform.system(), platform.machine())'
```

On an Apple Silicon destination, expect `Darwin arm64` from that interpreter.
Check the host architecture separately; an arm64 terminal does not establish
that the host launches arm64 Python.

## Why migrate

On Intel Macs the locked Python 3.11/3.12 stack still selects Torch 2.2.2;
[the official advisory](https://github.com/advisories/GHSA-53q9-r3pm-6pq6)
lists 2.6.0 as the first patched release. The
[2.6.0 wheel list](https://pypi.org/project/torch/2.6.0/#files) has no Intel
macOS wheel. Do not load untrusted model checkpoints on the legacy setup.
A deprecation notice does not patch the package or clear the alert.

The [platform evidence matrix](../audits/platform-support-matrix-2026-11-05.md)
distinguishes a backend run under Rosetta from a native host journey. It is not
evidence of a complete migration from physical Intel hardware.

## Move a store without overwriting it

1. Note the source Cortex version, actual store backend, and configuration root
   (`CORTEX_CLAUDE_DIR` if set, otherwise `~/.claude`). Finish active sessions and stop clients or
   background jobs that can write to the source during staging. Save a private
   backup; it contains memories and may contain transcripts or connection data.
   Do not copy model caches, native wheels, or plugin binaries to solve a data
   migration. Install Cortex on the destination from the usual
   [documented channel](../../README.md#install).
2. Move the database **and** Cortex-owned files listed in the
   [backup inventory](../audits/owned-resources-backup-2026-11-05.md#3-what-a-backup-carries-by-store).
   That includes the wiki files as well as database tables, artifacts, profiles,
   and any undrained capture spool. Keep the original unchanged until the
   destination has passed the checks below.
3. Use a reserved destination root or database. Do not restore over an active
   install. Use the same Cortex version first where available; verify the data
   before upgrading. Keep source and destination from writing to the same
   store during verification.

### Default-path SQLite

This recipe covers `methodology/memory.db` within the source root. If
`CORTEX_MEMORY_DB_PATH` or `CORTEX_MEMORY_SQLITE_FALLBACK_PATH` redirects the
active store, the recipe would not capture that store. Do not proceed with
the default-path recipe in that case: snapshot the actual database with
SQLite's online backup API (not a raw copy of the live file) and inventory and
verify the associated files separately.

The existing Python backup and restore functions snapshot the SQLite database
with its WAL contents, seal the staged copy, verify manifest digests, and
refuse to overwrite a target. This is a manual invocation from an installed
Cortex Python environment, not a standalone backup command. Supply the actual
configuration root and two **new** directories. The backup directory must be
outside the source root. Transfer the complete staged directory, including
`cortex-backup-manifest.json`, using a private channel. The digest checks
verify that the restored files match the staged copy; they do not prove who
made the backup. Keep the original archive until cutover is verified.

```bash
python3 -c 'import sys; from pathlib import Path; from mcp_server.handlers.backup_snapshot import snapshot_backup; snapshot_backup(Path(sys.argv[1]), Path(sys.argv[2]), "sqlite")' "$SOURCE_ROOT" "$BACKUP"
python3 -c 'import sys; from pathlib import Path; from mcp_server.handlers.backup_restore import restore_backup; restore_backup(Path(sys.argv[1]), Path(sys.argv[2]))' "$BACKUP" "$DESTINATION_ROOT"
```

Verification: the documented commands were replayed with a synthetic
SQLite store on macOS arm64 and Python 3.12. They preserved a known memory,
wiki file and a queued capture file from a store with a WAL, passed SQLite's
integrity check, and refused to overwrite the destination. This checks that the
queued file was copied, not that the destination worker consumed it. It is not
a native Intel-to-arm64 or PostgreSQL migration test.

### PostgreSQL

For a user-managed database, use PostgreSQL's logical
[`pg_dump --format=custom`](https://www.postgresql.org/docs/current/app-pgdump.html) and
[`pg_restore --exit-on-error`](https://www.postgresql.org/docs/current/app-pgrestore.html)
into an empty database with compatible PostgreSQL, pgvector and pg_trgm.
The dump does not include cluster-wide roles or tablespaces: have the database
administrator prepare the required roles and tablespaces on the destination
before restoring, and verify object ownership and grants after restore. Require
zero restore errors before switching over; do not suppress a failure by
discarding ownership or grants. Move Cortex-owned files separately and keep
database credentials out of commands and logs. If keeping the same remote
database instead, confirm the old client is quiescent before pointing the
destination at it. This PostgreSQL procedure was not tested end to end here.

Cortex's backup functions currently **refuse a plugin-managed PostgreSQL
cluster**. A consistent logical dump of that store and a verified restore into
a user-managed destination are required before retiring its source; copying a
live cluster directory or starting with an empty SQLite store is not
migration. The [backup inventory](../audits/owned-resources-backup-2026-11-05.md#5-remaining-slices-of-731)
records this limit. Do not copy the old managed-backend marker into the new
root as a substitute for configuring the restored database. No turnkey
Intel-to-new-machine managed-cluster journey is verified here.

## Verify before switching over

Record `cortex-doctor manifest` on the source before moving, then on the
destination. The backup manifest verifies data copied from the archive;
it does not identify the running Cortex package. Compare package fingerprints
only when both are known and refer to the same build. If the artifact is
unknown, verify each installation against its own
[release checksums or attestations](../../SECURITY.md#supply-chain-assurance).
Do not expect different architecture-specific binaries to have the same digest.

Point the destination at the restored root and intended database. Check the
reported backend with `cortex-doctor`, compare memory/entity counts in the
same scope, and retrieve a known memory and wiki source. Compare known
embedding revisions and verified weight digests in the manifests. Matching
configured pins alone do not prove which model ran: a standalone manifest can
report `served: null`. Use a known `recall` on a verification copy with trusted
local weights, then check `get_telemetry`'s `embedding_mode` in the same host
session where the tool is available. The mode alone does not identify weights.

When weights, vector format and mode match, an architecture change alone
does not require re-embedding. If that evidence is missing, unknown or
inconsistent, do not claim parity or switch semantic retrieval over. Keep the
source and backup, confirm the model and vector format, or plan and test
re-embedding on a copy. `wiki_reindex` rebuilds wiki lookup indexes;
`ingest_codebase` with `force_reindex: true` rebuilds derived code graphs.
Neither restores lost memories or re-embeds the full memory store.
