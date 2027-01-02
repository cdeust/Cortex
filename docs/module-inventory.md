---
description: "Per-layer module inventory for mcp_server/ — extracted from CLAUDE.md (issue #114) so the root file stays under 200 lines."
---

# Module Inventory

Layer-by-layer catalogue of `mcp_server/`. This file is the curated/documented
subset that existed in CLAUDE.md before the #114 refactor — every module below
was already described there; nothing has been dropped.

Per-layer file counts are not recorded here. They change with every module
added, split or moved, and a count written into this page drifts without any
gate noticing: the four counts it carried until issue #563 no longer matched
the tree. Measure a layer when you need the number:

```
find mcp_server/<layer> -name "*.py" ! -name "__init__.py" ! -path "*__pycache__*" | wc -l
```

The module descriptions that follow are a **curated subset** (the modules
judged worth a one-line description when they were documented), not a 1:1
listing of every file in the layer. Treat gaps as "undocumented," not "does
not exist." The registered tools are listed in `docs/mcp-tools.md`.

## Dependency Rules

| Layer | May Import | Must NOT Import |
|---|---|---|
| **shared/** | Python stdlib only | core, infrastructure, handlers, server |
| **core/** | shared/ only | infrastructure, handlers, server, os/pathlib |
| **infrastructure/** | shared/, Python stdlib | core, handlers, server |
| **validation/** | shared/, errors/ | core, infrastructure, handlers |
| **errors/** | nothing | everything |
| **handlers/** | core, infrastructure, shared, validation, errors | server |
| **server/** | handlers, errors | core, infrastructure (except via handlers) |
| **hooks/** | infrastructure, core, shared | server |

## shared/ — Pure utility functions

- `text.py` — Keyword extraction with stopword filtering
- `categorizer.py` — 10-category work classification
- `similarity.py` — Jaccard similarity coefficient
- `hash.py` — DJB2 non-cryptographic hash
- `database_url.py` — `names_a_setting`/`names_a_database`/`named_setting`/`named_database_url`: which configured value is a setting or names a PostgreSQL database (not blank, not a whole unexpanded `${name}` token; a `${` inside a DSN is kept), the one rule the store, `cortex-migrate`, the hooks, the backend precedence (`CORTEX_MEMORY_STORE_BACKEND` included), `scripts/setup_db.py`, `scripts/setup.py`, `scripts/install-plugin.sh` and `scripts/launcher_backend.py` apply (issue #704)
- `project_ids.py` — Path ↔ project ID ↔ label ↔ domain ID conversion
- `yaml_parser.py` — Lightweight YAML frontmatter parser
- `types.py` — Pydantic models (ProfilesV2, DomainProfile, CognitiveStyle, etc.)
- `types_profiles.py` — Profile-specific Pydantic models
- `linear_algebra.py` — Dense vector math via numpy (dot, norm, cosine, project, clamp)
- `sparse.py` — Sparse vector operations (dict-based, topK, conversions)
- `temporal.py` — Date parsing, distance decay, recency boost (reference; PG does this server-side). Moved from `core/` (issue #406): stdlib-only (`math`/`re`/`datetime`), no dependency on core's business rules — `infrastructure/` (`pg_store_write.py`, `sqlite_store.py`) needed it directly and could not import `core/` per the dependency table above
- `temporal_normalize.py` — Free-form date → ISO 8601 for storage: honours a stated timezone or refuses the value (issue #252); separate from `temporal.py`, whose scoring may drop precision that storage may not. Moved from `core/` alongside `temporal.py`/`temporal_timezones.py` (issue #406) — same stdlib-only rationale
- `temporal_timezones.py` — Timezone policy for `temporal_normalize.normalize_date_to_iso`: a `tzinfos` resolver over the RFC 5322 §4.3 obs-zone table, refusing (never defaulting) an abbreviation it cannot resolve, so a stated zone is honoured or the date is rejected (issue #252). Moved from `core/` (issue #406)
- `near_dup_calibration.py` — Near-duplicate similarity threshold calibration (I6-D2, INC6.4) + connected-component grouping. Moved from `core/` (issue #406): `NamedTuple`-only, stdlib, `infrastructure/pg_store_near_dup.py` needed it directly
- `capture_source.py` — The `source` values of Cortex's own capture writers (`post_tool_capture`, `import`, `session`, `backfill:`, `seed:`) and `is_capture_source`, read by the low-signal filter of recall and trigger injection instead of tags (issue #706, ADR-1140)
- `write_class.py` — Write-class classification (M-D2/M-D3/7.4 single choke point: `classify_write_class`). Moved from `core/` (issue #406): stdlib-only (`collections.abc`/`typing`), `infrastructure/pg_store_write.py`/`pg_store_memory_reheat.py` needed it directly
- `wiki_frontmatter.py` — `PageDocument`, `parse_page`, `render_page` (YAML-ish frontmatter parsing/rendering). Moved from `core/` (issue: `infrastructure/wiki_store.py`+`wiki_schema_reader.py` needed the whole `wiki_pages` cluster directly and could not import `core/`): dataclasses/datetime only, zero I/O
- `wiki_page_builders.py` — `build_adr`/`build_spec`/`build_note`/etc. + shared maturity/sources helpers. Moved from `core/` alongside `wiki_frontmatter.py` — same rationale
- `wiki_index.py` — `build_index` (INDEX.md generation). Moved from `core/` alongside `wiki_frontmatter.py`
- `wiki_pages.py` — Composed public entry point re-exporting `wiki_frontmatter`/`wiki_page_builders`/`wiki_index`. Moved from `core/` alongside its three collaborators
- `wiki_layout.py` — `PAGE_KINDS`, `slugify`, page-path helpers. Moved from `core/`: `re`/`pathlib.PurePosixPath` only (no filesystem I/O — `PurePosixPath` is pure string manipulation)
- `wiki_sections.py` — One reading of a draft's sections for every consumer (`is_text`, `heading_of`, `body_of`, `titled_sections`): the Markdown renderer, the `wiki.pages` mirror and the curator all read a section through it, so a file and its row describe the same page (ADR-1071)
- `wiki_readme.py` — `build_plain_readme` (non-technical top-level README generation). Moved from `core/` alongside `wiki_layout.py`
- `wiki_frontmatter_validation.py` — `normalize_frontmatter`, the write-time choke point `infrastructure/wiki_store.py::write_page` runs on every full-page write (issue #107/#110). Moved from `core/` alongside `wiki_pages.py`
- `wiki_schema_loader.py` — Self-hosting wiki schema data model (`KindDefinition`/`ClassifierRule`/`ViewDefinition`/`TriggerDefinition`/`WikiRegistry`) + pure `str -> dataclass` parsers; the adapter (`infrastructure/wiki_schema_reader.py`) walks the filesystem and feeds file content through these (issue #126 port-and-adapter split). Moved from `core/` (issue: same infra→core violation as the rest of this cluster) — `re`/`dataclasses`/`pathlib.Path.stem` only, zero I/O of its own

## core/ — Pure business logic, zero I/O

*Cognitive Profiling:*
- `domain_detector.py` — 3-signal weighted domain classification
- `context_generator.py` — Human-readable profile text generation
- `pattern_extractor.py` — Entry points, recurring patterns, tool preferences, session shape
- `style_classifier.py` — Felder-Silverman cognitive style classification + EMA update
- `style_classifier_ema.py` — EMA update logic for style classification
- `bridge_finder.py` — Cross-domain connection detection (structural + analogical)
- `blindspot_detector.py` — Category, tool, and pattern gap analysis
- `profile_builder.py` — Profile orchestration (assembles all core modules)
- `tool_operation.py` — Common operation (edit/read) a native tool name stands for, so Claude `Edit` and Codex `apply_patch` count alike; opaque `exec` stays unclassified (issue #727)
- `profile_assembler.py` — Profile assembly from extracted components
- `blindspot_patterns.py` — Blind spot pattern definitions
- `session_shape.py` — Session shape analysis
- *(graph construction — `graph_builder*.py`, `graph_quality_scorer.py` — was extracted to the standalone **hypermnesia-mcp-viz** MCP along with the HTTP/3D visualization stack)*

*Behavioral Interpretability:*
- `sparse_dictionary.py` — Behavioral feature dictionary learning (OMP sparse coding, K-SVD)
- `sparse_dictionary_learning.py` — Dictionary learning algorithms
- `sparse_dictionary_activation.py` — Activation computation
- `persona_vector.py` — 12D persona vector with drift detection and context steering
- `behavioral_crosscoder.py` — Cross-domain behavioral feature persistence detection
- `attribution_tracer.py` — Pipeline attribution graph via perturbation-based tracing

*Memory Thermodynamics:*
- `thermodynamics.py` — Heat, surprise, importance, valence, metamemory
- `content_cues.py` — Language-aware decision/error/success cue detection for write-gate bypass (structural runtime markers + multilingual keyword sets, issue #158)
- `hierarchical_predictive_coding.py` — 3-level Friston free energy gate (sensory/entity/schema) replacing flat 4-signal
- `predictive_coding_flat.py` — Flat predictive coding fallback
- `predictive_coding_gate.py` — Gate decision logic
- `predictive_coding_signals.py` — Signal computation for predictive coding
- `coupled_neuromodulation.py` — DA/NE/ACh/5-HT coupled cascade with cross-channel effects (Doya 2002, Schultz 1997)
- `neuromodulation_channels.py` — Individual neuromodulator channel definitions
- `emotional_tagging.py` — Amygdala-inspired priority encoding (Qasim et al. 2023) with the Hebb 1955 inverted-U arousal curve
- `synaptic_tagging.py` — Retroactive promotion of weak memories sharing entities (Frey & Morris 1997)
- `curation.py` — Active curation logic (merge, link, create decisions)
- `engram.py` — Memory trace structure (Josselyn & Tonegawa 2020)
- `decay_cycle.py` — Thermodynamic cooling with stage-dependent rates
- `tripartite_synapse.py` — Astrocyte calcium dynamics, D-serine LTP facilitation, metabolic gating (Perea 2009)
- `tripartite_calcium.py` — Calcium dynamics computation for tripartite synapse
- `write_gate.py` — Write gate decision logic
- `write_post_store.py` — Post-store processing after memory write
- `memory_ingest.py` — Memory ingestion pipeline
- `memory_decomposer.py` — Decompose complex memories into atomic units
- `compression.py` — Full-text → gist → tag compression
- `staleness.py` — File-reference staleness scoring
- `response_budget.py` — Bounded MCP responses: total payload budget (measured 100k-char Claude Code MAX_MCP_OUTPUT_TOKENS cap × 0.75 UTF-16-divergence safety factor) + priority-weighted water-filling (budget proportional to retrieval score/heat, least relevant condensed first); truncated items keep ids for dynamic fetch-by-id
- `gist_extraction.py` — Deterministic gist (head + signal lines + tail) for oversized auto-captures; GIST_BUDGET = measured p90 curated memory length; full raw output lives in a filesystem artifact, one Read away (no truncation)

*Oscillatory & Cascade:*
- `oscillatory_clock.py` — Theta/gamma/SWR phase gating (Hasselmo 2005, Buzsaki 2015)
- `oscillatory_phases.py` — Phase definitions and gating logic
- `cascade.py` — Consolidation stages: LABILE → EARLY_LTP → LATE_LTP → CONSOLIDATED (Kandel 2001)
- `cascade_stages.py` — Stage definitions and transitions
- `cascade_advancement.py` — Stage advancement logic
- `pattern_separation.py` — DG orthogonalization + neurogenesis analog (Leutgeb 2007, Yassa & Stark 2011)
- `separation_core.py` — Core orthogonalization algorithms
- `neurogenesis.py` — Neurogenesis analog for pattern separation
- `schema_engine.py` — Cortical knowledge structures with Piaget accommodation (Tse 2007, Gilboa & Marlatte 2017)
- `schema_extraction.py` — Schema extraction from memories
- `interference.py` — Proactive/retroactive interference detection + sleep orthogonalization
- `interference_detection.py` — Interference detection algorithms
- `homeostatic_plasticity.py` — Synaptic scaling + BCM threshold (Turrigiano 2008, Abraham & Bear 1996)
- `homeostatic_health.py` — Homeostatic health metrics
- `dendritic_clusters.py` — Branch-specific nonlinear integration + priming (Kastellakis 2015)
- `dendritic_computation.py` — Branch-specific computation logic
- `two_stage_model.py` — Hippocampal-cortical transfer protocol (McClelland 1995)
- `two_stage_transfer.py` — Transfer protocol execution
- `emergence_tracker.py` — System-level metrics: forgetting curve, spacing effect, schema acceleration
- `emergence_metrics.py` — Emergence metric definitions
- `ablation.py` — Lesion study framework (41 ablatable units spanning the 36 neuroscience-grounded mechanisms)
- `active_forgetting.py` — Two independent dopaminergic forgetting circuits: permanent Rac1 trace erosion (chronic interference × stage vulnerability) + transient DAMB retrieval block (Davis & Zhong 2017, Sabandal et al. 2021)
- `ablation_report.py` — Ablation report generation

*Consolidation:*
- `consolidation_engine.py` — Orchestrates decay, compression, CLS, causal discovery
- `dual_store_cls.py` — Episodic → semantic memory consolidation (CLS)
- `dual_store_cls_abstraction.py` — CLS abstraction extraction
- `causal_graph.py` — PC Algorithm for causal discovery
- `reconsolidation.py` — Memory updating on access
- `replay.py` — Hippocampal replay for memory consolidation
- `replay_types.py` — Replay type definitions
- `replay_selection.py` — Replay candidate selection
- `replay_execution.py` — Replay execution logic
- `replay_formatting.py` — Replay result formatting
- `sleep_compute.py` — Dream replay, cluster summarization, re-embedding, auto-narration
- `synaptic_plasticity.py` — Public facade re-exporting LTP/LTD Hebbian learning + STDP causal direction + stochastic transmission + phase-gated plasticity (Hebb 1949, BCM 1982, Bi & Poo 1998, Markram 1998). Holds no implementation
- `synaptic_plasticity_stp.py` — Tsodyks-Markram short-term plasticity state/dynamics, noise injection, theta-phase gating; the leaf the other two depend on (stdlib-only imports, issue #233)
- `synaptic_plasticity_hebbian.py` — Hebbian learning algorithms
- `synaptic_plasticity_stochastic.py` — Stochastic transmission
- `microglial_pruning.py` — Complement-dependent edge elimination + orphan archival (Wang et al. 2020)

*Retrieval & Navigation:*
- `query_intent.py` — Intent classification (temporal/causal/semantic/entity/knowledge_update/multi_hop) + weight profiles
- `query_decomposition.py` — Multi-entity query splitting + entity extraction
- `retrieval_dispatch.py` — 3-tier dispatch (simple/mixed/deep) + WRRF weight computation
- `retrieval_signals.py` — Retrieval signal definitions and computation
- `query_router.py` — Query routing to appropriate retrieval tier
- `pg_recall.py` — PostgreSQL recall orchestration
- `reranker.py` — FlashRank ONNX cross-encoder reranking: lifecycle singleton + rerank entrypoints (client-side post-PG)
- `reranker_model.py` — FlashRank model identity, durable cache_dir, offline-fetch gate, `RerankerStatus`, weights sha256
- `reranker_identity.py` — Pure classification of the on-disk weights sha256 against the pinned digest of the published results (`absent`/`verified`/`mismatch`, #734)
- `embedding_weights_identity.py` — Pure classification of the cached embedding weights sha256 against the digest their Hugging Face blob is named by (`absent`/`unverifiable`/`verified`/`mismatch`, #734)
- `reranker_scoring.py` — Pure score-blending math: confidence gate, adaptive alpha, WRRF/CE blend
- `scoring.py` — BM25, n-gram, keyword scoring (reference; PG does this server-side)
- `spreading_activation.py` — Collins & Loftus 1975 semantic priming over entity graph
- `hdc_encoder.py` — 1024D bipolar HDC (bind/bundle/permute/similarity)
- `cognitive_map.py` — Successor Representation co-access graph + 2D projection
- `hopfield.py` — Hopfield network for content-addressable recall
- `fractal.py` — Hierarchical clustering (L0/L1/L2 levels)
- `fractal_clustering.py` — Clustering algorithm implementation
- `enrichment.py` — Doc2Query synthetic queries + concept synonym expansion
- `concept_vocabulary.py` — Concept vocabulary for synonym expansion
- `sensory_buffer.py` — Bounded pre-consolidation ring buffer
- `knowledge_graph.py` — Entity and relationship extraction
- `prospective.py` — Trigger-based proactive recall (keyword, time, file, domain)
- `memory_rules.py` — Neuro-symbolic rules system (soft/hard filtering)

*Analysis & Narrative:*
- `narrative.py` — Story generation from memories
- `metacognition.py` — Self-reflection on memory system performance
- `metacognition_analysis.py` — Metacognition analysis algorithms
- `session_critique.py` — Post-session analysis and improvement suggestions
- `session_critique_format.py` — Session critique output formatting
- `session_extractor.py` — Extracts memories from session transcripts

*Document Ingestion (issue #192):*
- `document_model.py` — Typed model for ingested documents (`ParsedDocument`/`DocumentSection`/`DocumentTable`/`DocumentProvenance`) — the shared normalization seam every adapter and the live-Confluence REST connector (enterprise-backlog#28) target
- `document_images.py` — Pure image inventory shared by the document parsers (one entry per image-naming element, linear in the input; issue #732)
- `docx_parser.py` — Pure OOXML WordprocessingML parser (`word/document.xml` string → `ParsedDocument`); stdlib `xml.etree` only
- `docx_relationships.py` — Pure parser of `word/_rels/document.xml.rels`: internal relationship id → package part name (OPC Annex A.3 resolution), so an image's `r:embed` names the member holding its bytes (issue #732)
- `confluence_parser.py` — Pure Confluence storage-format XHTML parser (entities + ac:/ri: namespaces pre-resolved) → `ParsedDocument`
- `document_normalizer.py` — `ParsedDocument` + provenance → wiki page markdown + memory payloads (skipped-image/empty notices, provenance stamping)

*Backup (issue #731):*
- `backup_manifest.py` — Versioned backup manifest: the class A resource table per backend (audit 2026-11-05), build from a scan, canonical JSON, parse refusing another format, version or table
- `backup_verify.py` — Names every resource and file on which a tree's scan disagrees with a backup manifest (absent, not in the manifest, content differs); the restore check of issue #731

*History of a repository (ADR-1148):*
- `history_model.py` — `HistoryEvent`, `HistoryFact` (decision, pitfall, reason) and its stored text form; a quote must be in its source word for word
- `history_text.py` — Cleaning (people trailers, e-mail addresses, HTML comments; `[…]` where a sentence loses words) and sentence cutting
- `history_events.py` — Commit, ticket or document → cleaned, redacted event; the same function reads and re-checks
- `history_extract.py` — Facts by rule, without a model; a reason the source does not give stays unknown
- `history_distill.py` — The contract with an agent that reads the events: batches, prompt, and refusal of an answer that is not in its event
- `history_scope.py` — The files a fact is about, and the lines that tie it to them
- `history_check.py`, `history_checker.py` — The check of a fact, run again each time before it is used
- `history_rank.py` — Which facts apply to a task or to files, and when to say nothing
- `history_recall.py` — The first facts that apply and whose check passes now
- `history_archive.py` — Every event whole, cut into passages; what says the same thing is told once (ADR-1160)
- `history_cochange.py` — Files that changed together (association rules over commits)

*Undocumented (measured, not yet catalogued individually):* `core/streaming/`
(5 files) and `core/context_assembly/` (14 files — 15 as of the issue #228
split, minus `active_retrieval.py`, deleted by issue #201 as unwired dead
code) plus ~100 additional top-level `core/` modules added
since the last curation pass — ast
extraction, capture normalization, redaction, abstention gating, adaptive
control/writing, backpressure, and other mechanisms not yet described above.
Run the measurement command in the header to get a current file listing.

## infrastructure/ — All I/O
- `backup_scan.py` — Reads one backup resource under the Cortex root and digests every file (SHA-256, size); refuses symlinks and special files (issue #731)
- `sqlite_snapshot.py` — One consistent copy of a live SQLite store by the online backup API in one step (WAL included), sealed to `journal_mode=DELETE` and `integrity_check`ed; refuses a missing or linked source and an existing target; `check_snapshot` re-runs `integrity_check` on a copy opened immutable before a restore (issue #731)
- `backup_stage.py` — The staging tree a backup is copied into: refused when non-empty or inside the Cortex root; plain file copy by relative POSIX path; writes and reads the manifest file at the top of the tree (issue #731)

- `config.py` — Centralized path constants via pathlib. The root (`CLAUDE_DIR`,
  default `~/.claude`) is overridable via `CORTEX_CLAUDE_DIR`; every other
  constant derives from it, so that one variable redirects the SQLite store,
  the wiki tree, profiles, and the session log together. This is the seam the
  test suite uses to bind to a throwaway tree (issue #219) — constants are
  bound at import time, so the variable must be set before the first import
- `file_io.py` — Generic JSON/text read/write operations
- `profile_store.py` — profiles.json persistence
- `session_store.py` — session-log.json persistence
- `brain_index_store.py` — brain-index.json reader
- `scanner.py` — Discovers memories + conversations from ~/.claude/
- `scanner_parse.py` — JSONL conversation parsing
- `mcp_client.py` — Async MCP client over stdio (JSON-RPC 2.0, version negotiation)
- `mcp_client_pool.py` — Singleton connection pool (lazy connect, reuse, idle timeout)
- `pg_store.py` — PostgreSQL + pgvector persistence: thin composition-root
  facade over the `Pg*Mixin` family below (issue: was a single 1384-line
  file over the 300-line §4.1 cap) — owns only `__init__`/`close` + the
  DDL-helper re-exports `mcp_server.migrate` imports from this path
- `pg_store_host.py` — `PgStoreHost` typed cross-mixin contract (DIP §5.1:
  mixins declare what they need from the composed class) + `MaterializedCursor`
- `pg_store_schema.py` — Connection creation + Phase 5 pool lifecycle
- `pg_store_ddl.py` — Pooled query execution (`_execute`) + DDL/schema migration
- `pg_store_serialize.py` — Embedding↔bytes, datetime normalization, row shaping
- `pg_store_write.py` — Memory INSERT path (SQL constant, param building, commit)
- `pg_store_supersede.py` — Atomic reconsolidation-supersession (chain-head CAS + anchor transfer)
- `pg_store_heat.py` — A3 canonical `heat_base` writers + homeostatic factor
- `pg_store_memory_meta.py` — Single-row memory metadata writers (importance/access/value/mood/protection/compression)
- `pg_store_search.py` — `recall_memories`/FTS/vector KNN (issue: the
  #399 trust/provenance-term port pushed this file to 301 lines, one
  over the 300-line §4.1 cap — downstream signal consumers split out
  into the module below)
- `pg_store_signals.py` — Spreading activation, Hopfield/HDC embedding fetches, temporal co-access graph feed
- `pg_store_entities.py` — Entity storage and retrieval
- `pg_store_relationships.py` — Relationship storage, co-activation strengthening
- `pg_store_queries.py` — Filtered/time-window memory read queries (issue
  #407: was 401 lines over cap — streaming reads and co-access JOINs split
  into the two modules below)
- `pg_store_query_stream.py` — Keyset-paginated / server-side-cursor streaming memory reads
- `pg_store_co_access.py` — Entity co-access / shared-entity JOIN queries
- `pg_store_checkpoint.py` — Ingest-run + session checkpoint persistence
- `pg_store_prospective.py` — Prospective (trigger-based) memory CRUD
- `pg_store_procedural.py` — Procedural skill/habit CRUD (B1)
- `pg_store_archive.py` — Schema-mismatch memory archive
- `pg_store_engram.py` — Engram slot allocation (Josselyn & Tonegawa 2020)
- `pg_store_cortical_schema.py` — Cortical knowledge-structure ("schema", Tse 2007) CRUD — named to avoid colliding with `pg_store_ddl.py`'s unrelated database-DDL "schema" vocabulary
- `pg_store_rules.py` — Rule storage and retrieval
- `pg_store_stats.py` — Diagnostics/dashboard reads + grooming staleness (issue
  #407: was 406 lines over cap — cascade stage transitions and CLS/
  oscillatory/interference queries split into the two modules below)
- `pg_store_consolidation_stage.py` — Cascade consolidation-stage writers/readers (Kandel 2001)
- `pg_store_cls.py` — CLS queries (McClelland 1995) + oscillatory-clock state + interference detection
- `pg_schema.py` — DDL, extensions, PL/pgSQL stored procedures, migrations
- `memory_config.py` — Runtime configuration (DATABASE_URL, env vars with CORTEX_MEMORY_ prefix)
- `backend_marker.py` — Persisted plugin backend selection: reads `~/.claude/methodology/backend.json` (written by `scripts/install-plugin.sh`) and resolves it into `CORTEX_MEMORY_STORE_BACKEND` for the launcher, hooks, and doctor; a `managed` marker attaches the process to the plugin's own PostgreSQL server (ADR-1114)
- `managed_pg.py` — The managed PostgreSQL server's cluster root (`~/.claude/methodology/managed-pg`), its three `flock` files and `attach`/`detach` for every surface (ADR-1114)
- `managed_pg_supervisor.py` — The detached process that owns one managed server: starts it, waits for its last client, stops it (ADR-1114)
- `managed_pg_server.py` — Starts and stops the managed postmaster; a postmaster is ours only when its PID and kernel start time are the ones recorded at spawn (ADR-1114)
- `code_graph_cache.py` — Code-graph cache ownership: writes `cortex-root.json` (the project root a graph under `~/.cache/cortex/code-graphs/` was built from) and prunes graphs whose root no longer exists; a directory without the marker is reported and kept (issue #711)
- `managed_pg_process.py` — Kernel facts and waits: process start time, liveness, exit and directory events (kqueue, inotify + pidfd), no timer (ADR-1114)
- `managed_pg_pidfile.py` — `postmaster.pid` of one managed cluster: the recorded postmaster's kernel proof, and whether the file's named process is its writer (kernel start time vs line 3) (ADR-1114)
- `managed_pg_liveness.py` — A client never takes a `running` status whose recorded postmaster is dead: it waits for the supervisor's restart on directory events (ADR-1114)
- `managed_pg_protocol.py` — Stdlib SCRAM-SHA-256 handshake proving the server holds the cluster's password and accepts connections (ADR-1114)
- `memory_store.py` — Memory store abstraction
- `embedding_engine.py` — Vector embeddings (384-dim, sentence-transformers)
- `embedding_weights_cache.py` — Locates the pinned snapshot's `model.safetensors` in the hub cache the engine loads from, reads its blob link and sha256 (#734)
- `artifact_store.py` — Content-addressed raw-output artifacts (`~/.claude/methodology/artifacts/<yyyy-mm>/<sha256[:16]>.md`) backing gist+pointer memories
- `agent_config.py` — Agent configuration and topic scoping
- `wiki_schema_reader.py` — Filesystem adapter for `shared/wiki_schema_loader.py`'s data model/parsers; walks `wiki/_kinds|_rules|_views|_triggers/` and builds a `WikiRegistry` (issue #126 port-and-adapter split)
- `wiki_store.py` — Wiki filesystem read/write primitives (`read_page`/`write_page`); listing/append (`wiki_pages_listing.py`) and reindex (`wiki_reindex_io.py`) split out (issue: 439 lines over the 300-line §4.1 cap, pre-existing, surfaced while fixing infra→core layer violations in this subsystem — see `mcp_server.handlers.wiki_memory_sync`)
- `wiki_pages_listing.py` — `append_section`/`list_pages`/`next_adr_number`
- `wiki_reindex_io.py` — Best-effort `.generated/INDEX.md`/`README.md` rebuild + superseded-page cleanup after a wiki write
- `document_reader.py` — Reads a .docx (unzips `word/document.xml`) or a Confluence XHTML export off disk into the string its pure parser consumes; raises `DocumentReadError` on a bad container/decoding (issue #192)
- `docx_media_reader.py` — Reads a .docx's `word/_rels/document.xml.rels` text and streams the named media parts through SHA-256 (`sha256:<hex>`, size) without holding them in memory (issue #732)
- `history_git.py` — Reads commits, trees, blobs and reverts of the local clone; never fetches, never reads who wrote a commit (ADR-1148)
- `history_tickets.py` — Reads the ticket export written by `scripts/export_history_tickets.py` (ADR-1148)
- `history_ledger.py` — One project's history facts and quoted tickets, `~/.claude/methodology/history/<project-id>/` (ADR-1148)
- `history_archive_file.py` — The files of the whole archive, beside them (ADR-1160)
- `history_index.py` — Word search over the archive, SQLite FTS5 in memory (ADR-1160)
- `history_vectors.py` — The vectors of its passages, kept while their text stands (ADR-1160)
- `workflow_graph_source_ast.py` — `WorkflowGraphASTSource`, the AST-layer workflow-graph loader (ADR-0046); composition point over the three modules below (issue #275 split — was one 1029-line file)
- `ap_sync_loop.py` — `_SyncLoop`, the cross-loop sync/drain primitive pinning one event loop across an `APBridge` caller's lifetime (issue #258: drains cancelled tasks before stopping the loop, closing the "Task was destroyed but it is pending!" GC-warning race)
- `workflow_graph_ast_symbols.py` — AST *symbol* loading: the AP label set, the symbol-type mapping, and the per-label batched query + WHERE-clause construction
- `workflow_graph_ast_edges.py` — AST *edge* loading: the ~89 AP rel-table (CALLS/IMPORTS/MEMBER_OF/USES) batched queries
- `workflow_graph_ast_response.py` — `as_list`, normalizes AP's `query_graph` `{columns, rows}` response shape into plain dicts (shared by the symbols + edges modules); `normalize_search_hits`, the same normalization seam applied to `search_codebase` hits (split out of `workflow_graph_source_ast.py::WorkflowGraphASTSource.search_codebase`, over the 300-line cap, PR #449 review round 2)

Note: `pg_store.py` persists to PostgreSQL when configured (the
`install-plugin.sh --postgres` opt-in or an explicit `DATABASE_URL`);
see `PRIVACY.md` for the SQLite default used by plugin installs and `.mcpb`/Cowork
launches — this file does not assert PostgreSQL is mandatory (that assertion
was the drift #114 was filed against).

## handlers/ — Composition roots

60 standalone tools + 3 upstream-integration tools conditionally registered
(63 total) + a `handlers/consolidation/` subpackage + per-tool helpers. See
`docs/mcp-tools.md` for the full tool catalogue with purpose and target
latency.

## validation/

- `schemas.py` — Per-tool argument validation

## errors/

- `__init__.py` — MethodologyError, ValidationError, StorageError, AnalysisError, McpConnectionError

## server/

MCP tool registration + composition roots. The HTTP visualization stack
(galaxy/trace/wiki/knowledge/board UI) was extracted to the standalone
**hypermnesia-mcp-viz** MCP, which reads this same store read-only.

## hooks/ — Session lifecycle automation

- `session_lifecycle.py` — SessionEnd hook for automatic profile updates
- `session_start.py` — SessionStart hook: injects anchored + hot memories + checkpoint state
- `post_tool_capture.py` — PostToolUse auto-capture hook
- `compaction_checkpoint.py` — Saves state before context compaction
