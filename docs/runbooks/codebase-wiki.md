# Export a codebase wiki

Run once from the installed Cortex Python environment:

    python -m mcp_server.handlers.codebase_wiki /path/to/checkout --output-dir /path/to/new-wiki

The output directory must not already exist. On success stdout is the absolute
path to its index.md. The Claude Code skill cortex-codebase-wiki calls the same
entry through the plugin's prepared launcher:

    python3 "$CLAUDE_PLUGIN_ROOT/scripts/codebase_wiki.py" /path/to/checkout --output-dir /path/to/new-wiki

This launch uses only the ready Python dependency set. It wires the shared core
adapters before dispatch, but does not configure a storage backend, open the
Cortex store, start a model, or install or update either project.

## Codebase prerequisite

The upstream binary must expose analyze_codebase and export_wiki_skeleton in its
full MCP profile. To select a compatible, independently verified build, pass
--codebase-bin /absolute/path/to/ai-architect-mcp-codebase. The named release
v0.15.0 predates the export. A build from a newer source revision can have the
same version string, so the command checks tools/list before indexing.

Sources: [Codebase export PR #538](https://github.com/cdeust/ai-architect-mcp-codebase/pull/538),
[v0.15.0 tag](https://github.com/cdeust/ai-architect-mcp-codebase/tree/v0.15.0),
and [Cortex #357](https://github.com/cdeust/Cortex/issues/357).

## Scope

Codebase does the indexing, resolution, clustering, and skeleton export. Cortex
ingests the exported JSON and verifies its schema, byte digest, and community
count against the analysis. It writes one Markdown page per community and a
link index. On POSIX, the generated files are owner-only. It does not derive
new claims, generate narrative, model how a
community should be split, or write to the operator's memory store. The temporary
graph store and Claude home disappear on success or failure. Zero communities
is an explicit result, not a missing file or an implicit success.

## Completion ledger for #357

| Criterion | Local witness |
|---|---|
| One entry point prints an absolute path and an index for an unindexed checkout | CLI process test with a stdio Codebase contract fixture |
| Index links resolve | CLI test walks each rendered link and opens its target |
| Missing index, resolve, cluster or export produces an actionable error | CLI tests assert the diagnostic and lack of an output directory |
| Nominal run produces no warnings | CLI test asserts empty stderr |
| Wiring only | Existing tools perform graph analysis and export; the adapter formats only the existing records |
| Temporary state | CLI test uses a sentinel store and verifies no inherited test credential, no live-store changes and scratch cleanup |
| Empty input explicit | CLI test checks zero communities and precisely one file |
| Recorded proof | This ledger; it is not evidence that the benchmark in Codebase #197 ran |

The stdio fixture verifies the protocol and the real CLI entry point. It is not a
substitute for a native Codebase run against a compatible release or a verified
source build.

### Native control, 2026-12-18

Apple Silicon macOS, Python 3.13.7, Cortex base 8f09f43. The upstream
source revision was 3e900547b9de896a51cd328986e64182d15cd006. Its local
Rust 1.95.0 build:

    cargo +1.95.0 build --locked --release --jobs 3 --bin ai-architect-mcp-codebase

Binary SHA-256 for this control:
8c53320ff1f24626d36d744d3ed7ce31a93b9ff359ddcba37e60c4b051b5f37c.

Quality check: one invocation on a fresh synthetic Python source tree returned
the absolute index path, one community and one resolving link. The direct and
installed entry points produced byte-identical Markdown. The installed command
also produced a valid index with zero communities for an empty tree. The
prepared dependency set was isolated; a separate invocation with no dependency
set returned the explicit preparation diagnostic with no installer started.
Both runs left the temporary store sentinel unchanged and cleared the graph
working directory. An incomplete Python file produced one upstream community
with no members: the index retains that community and explicitly reports zero
citable members and no structural claims. Codebase emitted its startup banner
and no warnings.

Re-run the automated contracts:

    python -m pytest --noconftest --override-ini addopts= -q -p no:randomly -o asyncio_default_fixture_loop_scope=function tests_py/handlers/test_codebase_wiki_cli.py tests_py/scripts/test_codebase_wiki_launcher.py

13 passed. This is a functional control, not a head-to-head benchmark. No full
hosted pipeline result or released upstream artifact is claimed.
