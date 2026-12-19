---
name: cortex-codebase-wiki
description: Create a deterministic local wiki from a Codebase graph with one command. Use for codebase-to-wiki, not wiki authoring from memories.
---

Run the existing plugin launcher once with absolute paths. If Codebase is not on
PATH, append --codebase-bin and the exact path to the compatible binary.

    python3 "$CLAUDE_PLUGIN_ROOT/scripts/codebase_wiki.py" CHECKOUT --output-dir NEW_WIKI_DIRECTORY

Return its absolute index path. On failure report the command's diagnostic verbatim;
do not split the pipeline into manual tools, install anything, or generate prose.
