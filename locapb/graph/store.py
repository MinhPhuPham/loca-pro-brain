"""SQLite-backed code graph storage with BFS traversal, FTS5 search, and risk scoring."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 2

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS nodes (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    qualified_name  TEXT UNIQUE NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('File','Class','Function','Test','Type')),
    name            TEXT NOT NULL,
    file_path       TEXT NOT NULL,
    line_start      INTEGER,
    line_end        INTEGER,
    file_hash       TEXT,
    params          TEXT,
    return_type     TEXT,
    modifiers       TEXT,
    community_id    INTEGER REFERENCES communities(id),
    risk_score      REAL DEFAULT 0.0,
    confidence      TEXT DEFAULT 'EXTRACTED',
    extra           TEXT,
    updated_at      TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE INDEX IF NOT EXISTS idx_nodes_file ON nodes(file_path);
CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
CREATE INDEX IF NOT EXISTS idx_nodes_name ON nodes(name);
CREATE INDEX IF NOT EXISTS idx_nodes_community ON nodes(community_id);
CREATE INDEX IF NOT EXISTS idx_nodes_risk ON nodes(risk_score DESC);

CREATE TABLE IF NOT EXISTS edges (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    source_qualified  TEXT NOT NULL,
    target_qualified  TEXT NOT NULL,
    kind              TEXT NOT NULL CHECK (kind IN (
        'CALLS','IMPORTS_FROM','INHERITS','IMPLEMENTS','CONTAINS','TESTED_BY','DEPENDS_ON',
        'WRITES_DB','CALLS_EXTERNAL','RAISES','EMITS_EVENT','WRITES_FILE'
    )),
    line              INTEGER,
    weight            REAL DEFAULT 1.0,
    confidence        TEXT DEFAULT 'EXTRACTED',
    UNIQUE(source_qualified, target_qualified, kind)
);

CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_qualified);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_qualified);
CREATE INDEX IF NOT EXISTS idx_edges_kind ON edges(kind);

CREATE TABLE IF NOT EXISTS flows (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT,
    entry_point TEXT NOT NULL,
    criticality REAL DEFAULT 0.0,
    node_chain  TEXT,
    created_at  TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS flow_memberships (
    node_id INTEGER REFERENCES nodes(id),
    flow_id INTEGER REFERENCES flows(id),
    PRIMARY KEY (node_id, flow_id)
);

CREATE TABLE IF NOT EXISTS communities (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT,
    label      TEXT,
    cohesion   REAL DEFAULT 0.0,
    size       INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS file_meta (
    file_path  TEXT PRIMARY KEY,
    hash       TEXT NOT NULL,
    mtime      REAL,
    language   TEXT,
    parsed_at  TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
    qualified_name, name, file_path,
    content=nodes, content_rowid=id
);

-- Triggers to keep FTS in sync
CREATE TRIGGER IF NOT EXISTS nodes_ai AFTER INSERT ON nodes BEGIN
    INSERT INTO nodes_fts(rowid, qualified_name, name, file_path)
    VALUES (new.id, new.qualified_name, new.name, new.file_path);
END;

CREATE TRIGGER IF NOT EXISTS nodes_ad AFTER DELETE ON nodes BEGIN
    INSERT INTO nodes_fts(nodes_fts, rowid, qualified_name, name, file_path)
    VALUES ('delete', old.id, old.qualified_name, old.name, old.file_path);
END;

CREATE TRIGGER IF NOT EXISTS nodes_au AFTER UPDATE ON nodes BEGIN
    INSERT INTO nodes_fts(nodes_fts, rowid, qualified_name, name, file_path)
    VALUES ('delete', old.id, old.qualified_name, old.name, old.file_path);
    INSERT INTO nodes_fts(rowid, qualified_name, name, file_path)
    VALUES (new.id, new.qualified_name, new.name, new.file_path);
END;
"""


@dataclass
class Node:
    id: int
    qualified_name: str
    kind: str
    name: str
    file_path: str
    line_start: int | None = None
    line_end: int | None = None
    file_hash: str | None = None
    params: str | None = None
    return_type: str | None = None
    modifiers: str | None = None
    community_id: int | None = None
    risk_score: float = 0.0
    confidence: str = "EXTRACTED"
    extra: str | None = None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Node:
        valid_keys = {f.name for f in cls.__dataclass_fields__.values()}
        return cls(**{k: row[k] for k in row.keys() if k in valid_keys})


@dataclass
class Edge:
    id: int
    source_qualified: str
    target_qualified: str
    kind: str
    line: int | None = None
    weight: float = 1.0

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> Edge:
        return cls(**{k: row[k] for k in row.keys()})


@dataclass
class ImpactResult:
    """Result of a blast-radius BFS query."""
    seeds: list[Node]
    forward: list[Node]  # callees (BFS forward)
    backward: list[Node]  # callers (BFS backward)
    all_nodes: list[Node] = field(default_factory=list)

    @property
    def total_count(self) -> int:
        return len(self.seeds) + len(self.forward) + len(self.backward)


@dataclass
class Community:
    id: int
    name: str | None
    label: str | None
    cohesion: float
    size: int


class GraphStore:
    """SQLite-backed code graph with BFS traversal and FTS5 search."""

    def __init__(self, db_path: Path | str):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn: sqlite3.Connection | None = None

    @property
    def conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self._conn = sqlite3.connect(str(self.db_path))
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._init_schema()
        return self._conn

    def _init_schema(self) -> None:
        self.conn.executescript(SCHEMA_SQL)
        # Track schema version + run migrations
        existing = self.conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        if existing is None:
            existing = 0
        if existing < SCHEMA_VERSION:
            self._run_migrations(existing)
            self.conn.execute(
                "INSERT OR REPLACE INTO schema_version (version) VALUES (?)",
                (SCHEMA_VERSION,),
            )
            self.conn.commit()

    def _run_migrations(self, from_version: int) -> None:
        """Run schema migrations incrementally."""
        import logging
        logger = logging.getLogger(__name__)

        if from_version < 2:
            # v2: added confidence to nodes/edges, flow_memberships, mtime
            for stmt in [
                "ALTER TABLE nodes ADD COLUMN confidence TEXT DEFAULT 'EXTRACTED'",
                "ALTER TABLE edges ADD COLUMN confidence TEXT DEFAULT 'EXTRACTED'",
                "ALTER TABLE file_meta ADD COLUMN mtime REAL",
            ]:
                try:
                    self.conn.execute(stmt)
                except Exception:
                    pass  # Column may already exist
            logger.info("Migrated graph.db to v2")

        if from_version < 3:
            # v3: future migrations go here
            pass

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    # --- Node Operations ---

    def upsert_node(
        self,
        qualified_name: str,
        kind: str,
        name: str,
        file_path: str,
        line_start: int | None = None,
        line_end: int | None = None,
        file_hash: str | None = None,
        params: str | None = None,
        return_type: str | None = None,
        modifiers: str | None = None,
        extra: str | None = None,
    ) -> int:
        """Insert or update a node. Returns the node ID."""
        cursor = self.conn.execute(
            """INSERT INTO nodes (qualified_name, kind, name, file_path,
                   line_start, line_end, file_hash, params, return_type, modifiers, extra, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
               ON CONFLICT(qualified_name) DO UPDATE SET
                   kind=excluded.kind, name=excluded.name, file_path=excluded.file_path,
                   line_start=excluded.line_start, line_end=excluded.line_end,
                   file_hash=excluded.file_hash, params=excluded.params,
                   return_type=excluded.return_type, modifiers=excluded.modifiers,
                   extra=excluded.extra,
                   updated_at=strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
            """,
            (qualified_name, kind, name, file_path, line_start, line_end,
             file_hash, params, return_type, modifiers, extra),
        )
        self.conn.commit()
        return cursor.lastrowid or 0

    def get_node(self, qualified_name: str) -> Node | None:
        row = self.conn.execute(
            "SELECT * FROM nodes WHERE qualified_name = ?", (qualified_name,)
        ).fetchone()
        return Node.from_row(row) if row else None

    def get_nodes_by_file(self, file_path: str) -> list[Node]:
        rows = self.conn.execute(
            "SELECT * FROM nodes WHERE file_path = ?", (file_path,)
        ).fetchall()
        return [Node.from_row(r) for r in rows]

    def get_nodes_by_files(self, file_paths: list[str]) -> list[Node]:
        if not file_paths:
            return []
        placeholders = ",".join("?" * len(file_paths))
        rows = self.conn.execute(
            f"SELECT * FROM nodes WHERE file_path IN ({placeholders})", file_paths
        ).fetchall()
        return [Node.from_row(r) for r in rows]

    def delete_nodes_by_file(self, file_path: str) -> int:
        """Delete all nodes for a file. Returns count deleted."""
        nodes = self.get_nodes_by_file(file_path)
        qnames = [n.qualified_name for n in nodes]
        node_ids = [n.id for n in nodes]
        if qnames:
            placeholders = ",".join("?" * len(qnames))
            # Delete edges referencing these nodes
            self.conn.execute(
                f"DELETE FROM edges WHERE source_qualified IN ({placeholders}) OR target_qualified IN ({placeholders})",
                qnames + qnames,
            )
        if node_ids:
            # Delete flow_memberships referencing these nodes
            id_placeholders = ",".join("?" * len(node_ids))
            self.conn.execute(
                f"DELETE FROM flow_memberships WHERE node_id IN ({id_placeholders})",
                node_ids,
            )
        cursor = self.conn.execute("DELETE FROM nodes WHERE file_path = ?", (file_path,))
        self.conn.commit()
        return cursor.rowcount

    def count_nodes(self, kind: str | None = None) -> int:
        if kind:
            return self.conn.execute(
                "SELECT COUNT(*) FROM nodes WHERE kind = ?", (kind,)
            ).fetchone()[0]
        return self.conn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]

    def count_files(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM file_meta").fetchone()[0]

    # --- Edge Operations ---

    def upsert_edge(
        self,
        source_qualified: str,
        target_qualified: str,
        kind: str,
        line: int | None = None,
        weight: float = 1.0,
    ) -> None:
        self.conn.execute(
            """INSERT INTO edges (source_qualified, target_qualified, kind, line, weight)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(source_qualified, target_qualified, kind) DO UPDATE SET
                   line=excluded.line, weight=excluded.weight
            """,
            (source_qualified, target_qualified, kind, line, weight),
        )

    def get_callers(self, qualified_name: str) -> list[Node]:
        """Get nodes that call/reference the given node (backward edges)."""
        rows = self.conn.execute(
            """SELECT n.* FROM nodes n
               JOIN edges e ON e.source_qualified = n.qualified_name
               WHERE e.target_qualified = ?
               AND e.kind IN ('CALLS', 'IMPORTS_FROM')
            """,
            (qualified_name,),
        ).fetchall()
        return [Node.from_row(r) for r in rows]

    def get_callees(self, qualified_name: str) -> list[Node]:
        """Get nodes called/referenced by the given node (forward edges)."""
        rows = self.conn.execute(
            """SELECT n.* FROM nodes n
               JOIN edges e ON e.target_qualified = n.qualified_name
               WHERE e.source_qualified = ?
               AND e.kind IN ('CALLS', 'IMPORTS_FROM')
            """,
            (qualified_name,),
        ).fetchall()
        return [Node.from_row(r) for r in rows]

    def get_tests_for(self, qualified_name: str) -> list[Node]:
        """Get test nodes for the given node (direct TESTED_BY edges only)."""
        rows = self.conn.execute(
            """SELECT n.* FROM nodes n
               JOIN edges e ON e.source_qualified = n.qualified_name
               WHERE e.target_qualified = ? AND e.kind = 'TESTED_BY'
            """,
            (qualified_name,),
        ).fetchall()
        return [Node.from_row(r) for r in rows]

    def get_transitive_tests(self, qualified_name: str, max_depth: int = 3) -> list[Node]:
        """Get tests reachable through N hops of the call graph (CRG pattern).

        If test_checkout calls checkout() which calls processPayment(),
        then test_checkout transitively covers processPayment.
        """
        rows = self.conn.execute(
            """WITH RECURSIVE reach(qn, depth) AS (
                   SELECT ?, 0
                   UNION
                   SELECT e.source_qualified, r.depth + 1
                   FROM reach r
                   JOIN edges e ON e.target_qualified = r.qn
                   WHERE r.depth < ? AND e.kind IN ('CALLS', 'TESTED_BY')
               )
               SELECT DISTINCT n.* FROM nodes n
               JOIN reach r ON n.qualified_name = r.qn
               WHERE n.kind = 'Test'
            """,
            (qualified_name, max_depth),
        ).fetchall()
        return [Node.from_row(r) for r in rows]

    # --- BFS Impact Radius (Recursive CTE) ---

    def get_impact_radius(
        self,
        targets: list[str],
        depth: int = 2,
        limit: int = 200,
        detail_level: str = "standard",
    ) -> ImpactResult:
        """BFS blast-radius query using recursive CTE. Returns callers + callees.

        F6: detail_level controls token output size (CRG §5.5):
          - "standard": full results with all node details
          - "minimal": top 5 per direction, ~100 tokens vs ~800
        """
        if not targets:
            return ImpactResult(seeds=[], forward=[], backward=[])

        seeds = [n for t in targets if (n := self.get_node(t))]
        placeholders = ",".join("?" * len(targets))

        # In minimal mode, reduce BFS limit
        effective_limit = min(limit, 10) if detail_level == "minimal" else limit

        # Forward BFS (callees)
        forward_rows = self.conn.execute(
            f"""WITH RECURSIVE bfs(qn, depth) AS (
                    SELECT target_qualified, 1 FROM edges
                    WHERE source_qualified IN ({placeholders})
                    AND kind IN ('CALLS', 'IMPORTS_FROM')
                    UNION
                    SELECT e.target_qualified, bfs.depth + 1
                    FROM edges e JOIN bfs ON e.source_qualified = bfs.qn
                    WHERE bfs.depth < ? AND e.kind IN ('CALLS', 'IMPORTS_FROM')
                )
                SELECT DISTINCT n.* FROM nodes n
                JOIN bfs ON n.qualified_name = bfs.qn
                LIMIT ?
            """,
            targets + [depth, effective_limit],
        ).fetchall()

        # Backward BFS (callers)
        backward_rows = self.conn.execute(
            f"""WITH RECURSIVE bfs(qn, depth) AS (
                    SELECT source_qualified, 1 FROM edges
                    WHERE target_qualified IN ({placeholders})
                    AND kind IN ('CALLS', 'IMPORTS_FROM')
                    UNION
                    SELECT e.source_qualified, bfs.depth + 1
                    FROM edges e JOIN bfs ON e.target_qualified = bfs.qn
                    WHERE bfs.depth < ? AND e.kind IN ('CALLS', 'IMPORTS_FROM')
                )
                SELECT DISTINCT n.* FROM nodes n
                JOIN bfs ON n.qualified_name = bfs.qn
                LIMIT ?
            """,
            targets + [depth, effective_limit],
        ).fetchall()

        forward = [Node.from_row(r) for r in forward_rows]
        backward = [Node.from_row(r) for r in backward_rows]

        # F6: In minimal mode, truncate to top 5 per direction for token savings
        if detail_level == "minimal":
            forward = forward[:5]
            backward = backward[:5]

        return ImpactResult(
            seeds=seeds,
            forward=forward,
            backward=backward,
            all_nodes=seeds + forward + backward,
        )

    # --- FTS5 Search ---

    def search_nodes(self, query: str, kind: str | None = None, limit: int = 20) -> list[Node]:
        """Full-text search on node names and qualified names."""
        # Sanitize FTS query
        from locapb.core.security import sanitize_fts_query
        clean = sanitize_fts_query(query)
        fts_query = " OR ".join(f'"{term}"' for term in clean.split() if term)
        if not fts_query:
            return []

        if kind:
            rows = self.conn.execute(
                """SELECT n.* FROM nodes n
                   JOIN nodes_fts f ON n.id = f.rowid
                   WHERE nodes_fts MATCH ? AND n.kind = ?
                   ORDER BY rank LIMIT ?
                """,
                (fts_query, kind, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """SELECT n.* FROM nodes n
                   JOIN nodes_fts f ON n.id = f.rowid
                   WHERE nodes_fts MATCH ?
                   ORDER BY rank LIMIT ?
                """,
                (fts_query, limit),
            ).fetchall()
        return [Node.from_row(r) for r in rows]

    # --- File Metadata ---

    def upsert_file_meta(self, file_path: str, hash: str, language: str | None = None, mtime: float | None = None) -> None:
        self.conn.execute(
            """INSERT INTO file_meta (file_path, hash, mtime, language, parsed_at)
               VALUES (?, ?, ?, ?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
               ON CONFLICT(file_path) DO UPDATE SET
                   hash=excluded.hash, mtime=excluded.mtime,
                   language=excluded.language,
                   parsed_at=strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
            """,
            (file_path, hash, mtime, language),
        )
        self.conn.commit()

    def get_file_hash(self, file_path: str) -> str | None:
        row = self.conn.execute(
            "SELECT hash FROM file_meta WHERE file_path = ?", (file_path,)
        ).fetchone()
        return row["hash"] if row else None

    def get_all_file_paths(self) -> list[str]:
        rows = self.conn.execute("SELECT file_path FROM file_meta").fetchall()
        return [r["file_path"] for r in rows]

    def delete_file_meta(self, file_path: str) -> None:
        self.conn.execute("DELETE FROM file_meta WHERE file_path = ?", (file_path,))
        self.conn.commit()

    # --- Community Operations ---

    def upsert_community(
        self,
        community_id: int,
        name: str | None = None,
        label: str | None = None,
        cohesion: float = 0.0,
    ) -> None:
        size = self.conn.execute(
            "SELECT COUNT(*) FROM nodes WHERE community_id = ?", (community_id,)
        ).fetchone()[0]
        self.conn.execute(
            """INSERT INTO communities (id, name, label, cohesion, size)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET
                   name=excluded.name, label=excluded.label, cohesion=excluded.cohesion,
                   size=excluded.size
            """,
            (community_id, name, label, cohesion, size),
        )
        self.conn.commit()

    def get_community(self, community_id: int) -> Community | None:
        row = self.conn.execute(
            "SELECT * FROM communities WHERE id = ?", (community_id,)
        ).fetchone()
        if row:
            return Community(
                id=row["id"], name=row["name"], label=row["label"],
                cohesion=row["cohesion"], size=row["size"],
            )
        return None

    def get_all_communities(self) -> list[Community]:
        rows = self.conn.execute("SELECT * FROM communities ORDER BY size DESC").fetchall()
        return [
            Community(
                id=r["id"], name=r["name"], label=r["label"],
                cohesion=r["cohesion"], size=r["size"],
            )
            for r in rows
        ]

    def count_communities(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM communities").fetchone()[0]

    # --- Statistics ---

    def get_stats(self) -> dict[str, Any]:
        return {
            "total_nodes": self.count_nodes(),
            "total_files": self.count_files(),
            "total_communities": self.count_communities(),
            "nodes_by_kind": {
                kind: self.count_nodes(kind)
                for kind in ("File", "Class", "Function", "Test", "Type")
            },
            "total_edges": self.conn.execute("SELECT COUNT(*) FROM edges").fetchone()[0],
            "total_flows": self.conn.execute("SELECT COUNT(*) FROM flows").fetchone()[0],
        }

    def get_language_distribution(self) -> dict[str, int]:
        rows = self.conn.execute(
            "SELECT language, COUNT(*) as cnt FROM file_meta WHERE language IS NOT NULL GROUP BY language ORDER BY cnt DESC"
        ).fetchall()
        return {r["language"]: r["cnt"] for r in rows}

    def commit(self) -> None:
        self.conn.commit()
