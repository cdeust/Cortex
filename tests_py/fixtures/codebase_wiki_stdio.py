"""Rig the normal Codebase v1 MCP contract without a model or live store."""

import hashlib
import json
import os
import sys
from pathlib import Path

SCHEMA = "ai-architect.wiki-skeleton/1"


def result(message, value):
    print(
        json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": value}), flush=True
    )


def tool_payload(body):
    return {"content": [{"type": "text", "text": json.dumps(body)}]}


def analyze(args):
    checkout = Path(args["path"])
    scratch = Path(args["output_dir"])
    assert Path(os.environ["HOME"]) == scratch
    assert Path(os.environ["CLAUDE_DIR"]) == scratch
    assert Path(os.environ["XDG_DATA_HOME"]) == scratch
    assert "CORTEX_TEST_CREDENTIAL_MARKER" not in os.environ
    assert "DATABASE_URL" not in os.environ
    assert args["lsp"] is False
    mode = checkout.name
    graph = scratch / "graph"
    if mode != "missing-graph":
        graph.mkdir()
    counts = {"empty": 0, "unparseable": 1}
    stats = {
        "status": "ok",
        "graph_path": str(graph),
        "index": {},
        "resolve": {},
        "cluster": {"community_count": counts.get(mode, 2)},
    }
    for phase in ("index", "resolve", "cluster"):
        if mode == "missing-" + phase:
            del stats[phase]
    return graph, mode, stats


def export(graph, mode):
    assert not mode.startswith("missing-")
    community = {
        "kind": "community",
        "title": "Module",
        "members": [
            {"name": "calculate", "location": {"file": "src/example.py", "line": 1}}
        ],
        "coverage": [],
    }
    pages = [] if mode == "empty" else [community, community | {"title": "Another"}]
    if mode == "unparseable":
        pages = [community | {"members": []}]
    pages.append({"kind": "process", "title": "Not a community"})
    raw = json.dumps({"schema_version": SCHEMA, "pages": pages}).encode()
    artifact = graph.parent / "wiki_skeleton.json"
    artifact.write_bytes(raw)
    response = {
        "status": "ok",
        "artifact_path": str(artifact),
        "artifact_sha256": hashlib.sha256(raw).hexdigest(),
        "schema_version": SCHEMA,
    }
    if mode == "empty":
        response["warnings"] = [{"code": "no_community", "message": "No cluster"}]
    if mode == "wrong-hash":
        response["artifact_sha256"] = ""
    if mode == "wrong-count":
        response["artifact_path"] = str(artifact)
        raw = json.dumps({"schema_version": SCHEMA, "pages": []}).encode()
        artifact.write_bytes(raw)
        response["artifact_sha256"] = hashlib.sha256(raw).hexdigest()
    return response


def preflight(request, method):
    if method == "initialize":
        result(
            request,
            {
                "protocolVersion": request["params"]["protocolVersion"],
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "Codebase fixture", "version": "0.15.0"},
            },
        )
    elif method == "tools/list":
        names = ["analyze_codebase"]
        if Path(__file__).parent.name != "old-bin":
            names.append("export_wiki_skeleton")
        result(
            request,
            {
                "tools": [
                    {"name": name, "inputSchema": {"type": "object"}} for name in names
                ]
            },
        )
    else:
        return False
    return True


def main():
    assert sys.argv[1:] == ["--profile", "full"]
    graph = mode = None
    for line in sys.stdin:
        request = json.loads(line)
        if "id" not in request:
            continue
        method = request["method"]
        if preflight(request, method):
            continue
        if method == "tools/call":
            params = request["params"]
            if params["name"] == "analyze_codebase":
                assert graph is None and Path(__file__).parent.name != "old-bin"
                graph, mode, stats = analyze(params["arguments"])
                result(request, tool_payload(stats))
            else:
                assert params["name"] == "export_wiki_skeleton" and graph is not None
                assert Path(params["arguments"]["graph_path"]) == graph
                result(request, tool_payload(export(graph, mode)))
        else:
            raise AssertionError(method)


if __name__ == "__main__":
    main()
