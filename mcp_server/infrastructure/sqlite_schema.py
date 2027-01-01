"""SQLite schema: DDL for fallback storage when PostgreSQL is unavailable.

Pure DDL — no connection management.

source: ADR-0602"""

from __future__ import annotations

from mcp_server.infrastructure.cited_files import CITED_FILES_DDL
from mcp_server.infrastructure.sqlite_schema_predictions import (
    get_prediction_ddl,
)
from mcp_server.infrastructure.sqlite_schema_procedural import (
    get_procedural_ddl,
)
from mcp_server.infrastructure.sqlite_schema_wiki import get_wiki_ddl

# ── Core Tables ───────────────────────────────────────────────────────────

MEMORIES_DDL = """
CREATE TABLE IF NOT EXISTS memories (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    content                 TEXT NOT NULL,
    tags                    TEXT DEFAULT '[]',
    source                  TEXT DEFAULT '',
    domain                  TEXT DEFAULT '',
    directory_context       TEXT DEFAULT '',
    created_at              TEXT NOT NULL DEFAULT (datetime('now')),
    last_accessed           TEXT NOT NULL DEFAULT (datetime('now')),
    heat_base               REAL NOT NULL DEFAULT 1.0
                            CHECK (heat_base >= 0.0 AND heat_base <= 1.0),
    heat_base_set_at        TEXT NOT NULL DEFAULT (datetime('now')),
    no_decay                INTEGER NOT NULL DEFAULT 0,
    forgetting_pressure_accum REAL NOT NULL DEFAULT 0,
    surprise_score          REAL DEFAULT 0.0,
    importance              REAL DEFAULT 0.5,
    emotional_valence       REAL DEFAULT 0.0,
    confidence              REAL DEFAULT 1.0,
    access_count            INTEGER DEFAULT 0,
    useful_count            INTEGER DEFAULT 0,
    value                   REAL DEFAULT 0.5,
    source_attribution      TEXT DEFAULT 'unknown',
    capture_origin          TEXT NOT NULL DEFAULT 'unknown',
    stimulus_signature      TEXT DEFAULT '',
    extinction_strength     REAL DEFAULT 0.0
                            CHECK (extinction_strength >= 0.0
                                   AND extinction_strength <= 1.0),
    plasticity              REAL DEFAULT 1.0,
    stability               REAL DEFAULT 0.0,
    reconsolidation_count   INTEGER DEFAULT 0,
    last_reconsolidated     TEXT,
    store_type              TEXT DEFAULT 'episodic',
    compressed              INTEGER DEFAULT 0,
    compression_level       INTEGER DEFAULT 0,
    original_content        TEXT,
    is_protected            INTEGER DEFAULT 0,
    is_stale                INTEGER DEFAULT 0,
    slot_index              INTEGER,
    excitability            REAL DEFAULT 1.0,
    consolidation_stage     TEXT DEFAULT 'labile',
    hours_in_stage          REAL DEFAULT 0.0,
    replay_count            INTEGER DEFAULT 0,
    theta_phase_at_encoding REAL DEFAULT 0.0,
    encoding_strength       REAL DEFAULT 1.0,
    separation_index        REAL DEFAULT 0.0,
    interference_score      REAL DEFAULT 0.0,
    schema_match_score      REAL DEFAULT 0.0,
    schema_id               TEXT,
    hippocampal_dependency  REAL DEFAULT 1.0,
    is_benchmark            INTEGER DEFAULT 0,
    agent_context           TEXT DEFAULT '',
    is_global               INTEGER DEFAULT 0,
    is_team_decision         INTEGER NOT NULL DEFAULT 0,
    agent_private           INTEGER NOT NULL DEFAULT 0
);
"""

# source: ADR-0602
CURRENT_MEMORIES_VIEW_DDL = """
CREATE VIEW IF NOT EXISTS current_memories AS
    SELECT * FROM memories WHERE superseded_by_id IS NULL
"""

# source: ADR-9852 -- mirrors pg_schema.py's ON DELETE SET NULL links.
SUPERSESSION_DELETE_TRIGGER_DDL = """
CREATE TRIGGER IF NOT EXISTS trg_memories_supersession_delete
AFTER DELETE ON memories
BEGIN
    UPDATE memories SET superseded_by_id = NULL WHERE superseded_by_id = OLD.id;
    UPDATE memories SET supersedes_id = NULL WHERE supersedes_id = OLD.id;
END
"""

# source: ADR-9852 -- repair missing targets while preserving valid chain edges.
SUPERSESSION_REPAIRS: tuple[str, ...] = (
    "UPDATE memories SET superseded_by_id = NULL "
    "WHERE superseded_by_id IS NOT NULL AND NOT EXISTS "
    "(SELECT 1 FROM memories AS target WHERE target.id = memories.superseded_by_id)",
    "UPDATE memories SET supersedes_id = NULL "
    "WHERE supersedes_id IS NOT NULL AND NOT EXISTS "
    "(SELECT 1 FROM memories AS target WHERE target.id = memories.supersedes_id)",
)

HOMEOSTATIC_STATE_DDL = """
-- source: ADR-0602
CREATE TABLE IF NOT EXISTS homeostatic_state (
    domain      TEXT NOT NULL,
    write_class TEXT NOT NULL DEFAULT 'auto'
                CHECK (write_class IN ('auto', 'deliberate', 'derived', 'mechanical')),
    factor      REAL NOT NULL DEFAULT 1.0
                CHECK (factor > 0.0 AND factor < 10.0),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (domain, write_class)
);
"""

# source: ADR-0602
HOMEOSTATIC_FOLD_LOG_DDL = """
CREATE TABLE IF NOT EXISTS homeostatic_fold_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    domain      TEXT NOT NULL,
    write_class TEXT NOT NULL,
    factor      REAL NOT NULL,
    rows_folded INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

MEMORIES_FTS_DDL = """
CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
    content
);
"""
# source: ADR-0602

MEMORIES_VEC_DDL = """
CREATE VIRTUAL TABLE IF NOT EXISTS memories_vec USING vec0(
    embedding float[384]
);
"""

ENTITIES_DDL = """
CREATE TABLE IF NOT EXISTS entities (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    type            TEXT NOT NULL,
    domain          TEXT DEFAULT '',
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    last_accessed   TEXT NOT NULL DEFAULT (datetime('now')),
    heat            REAL DEFAULT 1.0,
    archived        INTEGER DEFAULT 0,
    -- source: ADR-0602
    origin          TEXT NOT NULL DEFAULT 'text_concept'
);
"""

RELATIONSHIPS_DDL = """
CREATE TABLE IF NOT EXISTS relationships (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    source_entity_id    INTEGER NOT NULL REFERENCES entities(id),
    target_entity_id    INTEGER NOT NULL REFERENCES entities(id),
    relationship_type   TEXT NOT NULL,
    weight              REAL DEFAULT 1.0,
    is_causal           INTEGER DEFAULT 0,
    confidence          REAL DEFAULT 1.0,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    last_reinforced     TEXT NOT NULL DEFAULT (datetime('now')),
    release_probability REAL DEFAULT 0.5,
    facilitation        REAL DEFAULT 0.0,
    depression          REAL DEFAULT 0.0
);
"""

STAGE_TRANSITIONS_DDL = """
CREATE TABLE IF NOT EXISTS stage_transitions (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_id           INTEGER NOT NULL,
    from_stage          TEXT NOT NULL,
    to_stage            TEXT NOT NULL,
    hours_in_prev_stage REAL DEFAULT 0.0,
    trigger             TEXT DEFAULT 'cascade',
    transitioned_at     TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

# source: ADR-0602
INJECTION_RECEIPTS_DDL = """
CREATE TABLE IF NOT EXISTS injection_receipts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  TEXT,
    channel     TEXT NOT NULL CHECK (
        channel IN ('recall', 'session_start', 'auto_recall', 'agent_briefing')
    ),
    emitted_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

INJECTION_RECEIPT_ITEMS_DDL = """
CREATE TABLE IF NOT EXISTS injection_receipt_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    receipt_id  INTEGER NOT NULL REFERENCES injection_receipts(id) ON DELETE CASCADE,
    memory_id   INTEGER NOT NULL,
    rank        INTEGER NOT NULL,
    score       REAL
);
"""

MEMORY_ENTITIES_DDL = """
CREATE TABLE IF NOT EXISTS memory_entities (
    memory_id   INTEGER NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    entity_id   INTEGER NOT NULL REFERENCES entities(id) ON DELETE CASCADE,
    PRIMARY KEY (memory_id, entity_id)
);
"""

PROSPECTIVE_MEMORIES_DDL = """
CREATE TABLE IF NOT EXISTS prospective_memories (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    content             TEXT NOT NULL,
    trigger_condition   TEXT NOT NULL,
    trigger_type        TEXT NOT NULL,
    target_directory    TEXT,
    is_active           INTEGER DEFAULT 1,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    triggered_at        TEXT,
    triggered_count     INTEGER DEFAULT 0,
    created_by          TEXT NOT NULL DEFAULT '',
    -- source: ADR-0602
    source_memory_id    INTEGER
);
"""

CHECKPOINTS_DDL = """
CREATE TABLE IF NOT EXISTS checkpoints (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id          TEXT DEFAULT 'default',
    directory_context   TEXT DEFAULT '',
    current_task        TEXT DEFAULT '',
    files_being_edited  TEXT DEFAULT '[]',
    key_decisions       TEXT DEFAULT '[]',
    open_questions      TEXT DEFAULT '[]',
    next_steps          TEXT DEFAULT '[]',
    active_errors       TEXT DEFAULT '[]',
    custom_context      TEXT DEFAULT '',
    epoch               INTEGER DEFAULT 0,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    is_active           INTEGER DEFAULT 1
);
"""

MEMORY_ARCHIVES_DDL = """
CREATE TABLE IF NOT EXISTS memory_archives (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    original_memory_id  INTEGER NOT NULL,
    content             TEXT NOT NULL,
    archived_at         TEXT NOT NULL DEFAULT (datetime('now')),
    mismatch_score      REAL DEFAULT 0.0,
    archive_reason      TEXT DEFAULT ''
);
"""

CONSOLIDATION_LOG_DDL = """
CREATE TABLE IF NOT EXISTS consolidation_log (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp           TEXT NOT NULL DEFAULT (datetime('now')),
    memories_added      INTEGER DEFAULT 0,
    memories_updated    INTEGER DEFAULT 0,
    memories_archived   INTEGER DEFAULT 0,
    duration_ms         INTEGER DEFAULT 0
);
"""

ENGRAM_SLOTS_DDL = """
CREATE TABLE IF NOT EXISTS engram_slots (
    slot_index          INTEGER PRIMARY KEY,
    excitability        REAL DEFAULT 0.5,
    last_activated      TEXT
);
"""

MEMORY_RULES_DDL = """
CREATE TABLE IF NOT EXISTS memory_rules (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    rule_type           TEXT NOT NULL DEFAULT 'soft',
    scope               TEXT NOT NULL DEFAULT 'global',
    scope_value         TEXT,
    condition           TEXT NOT NULL,
    action              TEXT NOT NULL,
    priority            INTEGER DEFAULT 0,
    is_active           INTEGER DEFAULT 1,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    -- source: ADR-0602
    source_memory_id    INTEGER
);
"""

SCHEMAS_DDL = """
CREATE TABLE IF NOT EXISTS schemas (
    id                      INTEGER PRIMARY KEY AUTOINCREMENT,
    schema_id               TEXT UNIQUE NOT NULL,
    domain                  TEXT DEFAULT '',
    label                   TEXT DEFAULT '',
    entity_signature        TEXT DEFAULT '{}',
    relationship_types      TEXT DEFAULT '[]',
    tag_signature           TEXT DEFAULT '{}',
    consistency_threshold   REAL DEFAULT 0.7,
    formation_count         INTEGER DEFAULT 0,
    assimilation_count      INTEGER DEFAULT 0,
    violation_count         INTEGER DEFAULT 0,
    last_updated            TEXT NOT NULL DEFAULT (datetime('now')),
    created_at              TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

OSCILLATORY_STATE_DDL = """
CREATE TABLE IF NOT EXISTS oscillatory_state (
    id          INTEGER PRIMARY KEY CHECK (id = 1),
    state_json  TEXT NOT NULL DEFAULT '{}'
);
"""

# source: ADR-0602
USER_MOOD_DDL = """
CREATE TABLE IF NOT EXISTS user_mood (
    user_id     TEXT PRIMARY KEY DEFAULT 'default',
    valence     REAL NOT NULL DEFAULT 0.0
                CHECK (valence >= -1.0 AND valence <= 1.0),
    arousal     REAL NOT NULL DEFAULT 0.0
                CHECK (arousal >= -1.0 AND arousal <= 1.0),
    updated_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
)
"""

# source: ADR-0602
USER_MOOD_SEED_DDL = """
INSERT OR IGNORE INTO user_mood (user_id, valence, arousal)
VALUES ('default', 0.0, 0.0)
"""

# source: ADR-0602

INDEXES_DDL: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_memories_heat_base ON memories (heat_base)",
    "CREATE INDEX IF NOT EXISTS idx_memories_domain ON memories (domain)",
    "CREATE INDEX IF NOT EXISTS idx_memories_store_type ON memories (store_type)",
    "CREATE INDEX IF NOT EXISTS idx_memories_created_at ON memories (created_at)",
    "CREATE INDEX IF NOT EXISTS idx_memories_stage ON memories (consolidation_stage)",
    "CREATE INDEX IF NOT EXISTS idx_entities_name ON entities (name)",
    "CREATE INDEX IF NOT EXISTS idx_entities_heat ON entities (heat)",
    "CREATE INDEX IF NOT EXISTS idx_prospective_active "
    "ON prospective_memories (is_active)",
    "CREATE INDEX IF NOT EXISTS idx_schemas_domain ON schemas (domain)",
    "CREATE INDEX IF NOT EXISTS idx_rel_pair_type ON relationships "
    "(source_entity_id, target_entity_id, relationship_type)",
    "CREATE INDEX IF NOT EXISTS idx_memories_agent_context ON memories (agent_context)",
]

# Indexes over columns that MIGRATIONS adds (is_global, superseded_by_id):
# created after the migrations, without a catch, so a failure is loud.
# source: issue #707 hosted unit job 122836728366: keep index lists CREATE-only.
POST_MIGRATION_REPAIRS_DDL = ["DROP INDEX IF EXISTS idx_memories_exact_content"]

POST_MIGRATION_INDEXES_DDL: list[str] = [
    "CREATE INDEX IF NOT EXISTS idx_memories_exact_text ON memories "
    "(content) WHERE superseded_by_id IS NULL",
    # source: ADR-9852 — delete-trigger lookups match PostgreSQL chain indexes.
    "CREATE INDEX IF NOT EXISTS idx_memories_superseded_by ON memories "
    "(superseded_by_id) WHERE superseded_by_id IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_memories_supersedes ON memories "
    "(supersedes_id) WHERE supersedes_id IS NOT NULL",
    # source: ADR-1109 -- a tie group past the recall pool is counted per
    # (capture_origin, agent_context) pair and filled with one ordered seek
    # per pair from these covering indexes: the group's equality column,
    # then the pair, then created_at DESC, id DESC order, then every column
    # the count and the fill test, so neither reads a table row nor sorts.
    "CREATE INDEX IF NOT EXISTS idx_memories_heat_tie ON memories "
    "(heat_base, capture_origin, agent_context, created_at, id, is_stale, "
    "superseded_by_id, is_global, domain, directory_context)",
    "CREATE INDEX IF NOT EXISTS idx_memories_created_tie ON memories "
    "(created_at, capture_origin, agent_context, id, heat_base, is_stale, "
    "superseded_by_id, is_global, domain, directory_context)",
]


def get_all_ddl() -> list[str]:
    """Return all DDL statements in execution order.

        Note: FTS5 and vec0 virtual tables are returned separately
        so callers can skip vec0 if sqlite-vec is not available.

    source: ADR-0602"""
    return [
        MEMORIES_DDL,
        HOMEOSTATIC_STATE_DDL,
        HOMEOSTATIC_FOLD_LOG_DDL,
        MEMORIES_FTS_DDL,
        # source: ADR-0602
        ENTITIES_DDL,
        RELATIONSHIPS_DDL,
        MEMORY_ENTITIES_DDL,
        CITED_FILES_DDL,
        STAGE_TRANSITIONS_DDL,
        INJECTION_RECEIPTS_DDL,
        INJECTION_RECEIPT_ITEMS_DDL,
        PROSPECTIVE_MEMORIES_DDL,
        CHECKPOINTS_DDL,
        MEMORY_ARCHIVES_DDL,
        CONSOLIDATION_LOG_DDL,
        ENGRAM_SLOTS_DDL,
        MEMORY_RULES_DDL,
        SCHEMAS_DDL,
        OSCILLATORY_STATE_DDL,
        USER_MOOD_DDL,
        USER_MOOD_SEED_DDL,
        *INDEXES_DDL,
        # source: ADR-0602
        *get_prediction_ddl(),
        *get_procedural_ddl(),
        *get_wiki_ddl(),
    ]


# ── Migrations ───────────────────────────────────────────────────────────
# Each migration adds columns that may be missing from older databases.
# Format: (table, column, type_and_default)  # noqa: ERA001 -- format doc, not code

MIGRATIONS: list[tuple[str, str, str]] = [
    ("memories", "is_benchmark", "INTEGER DEFAULT 0"),
    ("memories", "agent_context", "TEXT DEFAULT ''"),
    ("memories", "is_global", "INTEGER DEFAULT 0"),
    # source: ADR-1083 (project visibility).
    ("memories", "is_team_decision", "INTEGER NOT NULL DEFAULT 0"),
    # source: issue #718 (opt-in private agent scope, decided 2026-11-19)
    ("memories", "agent_private", "INTEGER NOT NULL DEFAULT 0"),
    ("memories", "stage_entered_at", "TEXT"),
    # source: ADR-0602
    ("prospective_memories", "created_by", "TEXT NOT NULL DEFAULT ''"),
    # source: ADR-0602
    ("memories", "supersedes_id", "INTEGER"),
    ("memories", "superseded_by_id", "INTEGER"),
    # source: ADR-0602
    ("memories", "value", "REAL DEFAULT 0.5"),
    # source: ADR-0602
    ("memories", "source_attribution", "TEXT DEFAULT 'unknown'"),
    # source: ADR-0602
    ("memories", "capture_origin", "TEXT NOT NULL DEFAULT 'unknown'"),
    # source: ADR-0602
    ("memories", "stimulus_signature", "TEXT DEFAULT ''"),
    # source: ADR-0602
    ("memories", "extinction_strength", "REAL DEFAULT 0.0"),
    # source: ADR-0602
    ("memories", "write_class", "TEXT DEFAULT 'deliberate'"),
    # source: ADR-0602
    ("memory_rules", "source_memory_id", "INTEGER"),
    ("prospective_memories", "source_memory_id", "INTEGER"),
    # source: ADR-0602
    ("memories", "embedding_model", "TEXT DEFAULT ''"),
    # source: #717 (event time kept apart from extraction time)
    (
        "wiki_claim_events",
        "event_time",
        'JSON NOT NULL DEFAULT \'{"kind": "unknown"}\'',
    ),
]

# source: ADR-0602
COLUMN_BACKFILLS: dict[tuple[str, str], str] = {
    # source: ADR-0602
    ("memories", "capture_origin"): "UPDATE memories SET capture_origin = 'legacy'",
}
