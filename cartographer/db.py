"""SQLite index store. One .db file per repo, no infrastructure."""
import sqlite3
import json
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS files (
    path TEXT PRIMARY KEY,
    lang TEXT,
    loc INTEGER,
    bytes INTEGER,
    hash TEXT,
    last_commit TEXT,
    churn_12m INTEGER DEFAULT 0,
    top_author TEXT,
    status TEXT DEFAULT 'active'     -- active | dead_candidate | excluded
);
CREATE TABLE IF NOT EXISTS symbols (
    id INTEGER PRIMARY KEY,
    file TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT,                       -- class | function | method | const
    line INTEGER,
    exported INTEGER DEFAULT 0,
    FOREIGN KEY(file) REFERENCES files(path)
);
CREATE INDEX IF NOT EXISTS idx_symbols_name ON symbols(name);
CREATE INDEX IF NOT EXISTS idx_symbols_file ON symbols(file);
CREATE TABLE IF NOT EXISTS refs (
    src TEXT NOT NULL,               -- file path
    dst TEXT NOT NULL,               -- file path
    kind TEXT,                       -- import | include | build
    confidence TEXT DEFAULT 'exact', -- exact | resolved | grep
    PRIMARY KEY (src, dst, kind)
);
CREATE INDEX IF NOT EXISTS idx_refs_src ON refs(src);
CREATE INDEX IF NOT EXISTS idx_refs_dst ON refs(dst);
CREATE TABLE IF NOT EXISTS db_touch (
    file TEXT NOT NULL,
    table_name TEXT NOT NULL,
    mode TEXT NOT NULL,              -- read | write
    PRIMARY KEY (file, table_name, mode)
);
CREATE TABLE IF NOT EXISTS entrypoints (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,              -- http_route | cli | job | consumer | main | handler
    name TEXT NOT NULL,              -- e.g. "POST /orders" or "cmd:reconcile"
    file TEXT NOT NULL,
    line INTEGER,
    confidence TEXT DEFAULT 'exact',
    runtime_hits INTEGER,            -- layer 4, nullable
    UNIQUE (kind, name, file)
);
CREATE TABLE IF NOT EXISTS annotations (
    file TEXT PRIMARY KEY,           -- module/file level LLM annotation (layer 5)
    hash TEXT,                       -- content hash annotation was computed against
    payload TEXT                     -- schema-validated JSON
);
CREATE TABLE IF NOT EXISTS closures (
    entrypoint_id INTEGER NOT NULL,
    file TEXT NOT NULL,
    PRIMARY KEY (entrypoint_id, file)
);
CREATE TABLE IF NOT EXISTS slices (
    id TEXT PRIMARY KEY,             -- slice-001
    name TEXT,
    kind TEXT DEFAULT 'vertical',    -- vertical | foundation | dead
    token_estimate INTEGER,
    status TEXT DEFAULT 'proposed'   -- proposed | approved | in_migration | complete
);
CREATE TABLE IF NOT EXISTS slice_files (
    slice_id TEXT NOT NULL,
    file TEXT NOT NULL,
    PRIMARY KEY (slice_id, file)
);
CREATE TABLE IF NOT EXISTS slice_entrypoints (
    slice_id TEXT NOT NULL,
    entrypoint_id INTEGER NOT NULL,
    PRIMARY KEY (slice_id, entrypoint_id)
);
"""


def connect(db_path: str) -> sqlite3.Connection:
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def set_meta(con, key, value):
    con.execute(
        "INSERT INTO meta(key,value) VALUES(?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)),
    )


def get_meta(con, key, default=None):
    row = con.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default
