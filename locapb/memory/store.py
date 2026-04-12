"""SQLite-backed workspace memory storage. Stores decisions, facts, patterns, entities, prompts, plans."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 2

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_version (
    version    INTEGER PRIMARY KEY,
    applied_at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS prompts (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp      TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    session_id     TEXT,
    task_type      TEXT,
    user_input     TEXT NOT NULL,
    intent_json    TEXT,
    files_touched  TEXT,
    nodes_involved TEXT,
    outcome        TEXT DEFAULT 'pending' CHECK (outcome IN ('pending','success','partial','failed')),
    outcome_note   TEXT,
    tokens_used    INTEGER,
    plan_id        TEXT
);

CREATE INDEX IF NOT EXISTS idx_prompts_session ON prompts(session_id);
CREATE INDEX IF NOT EXISTS idx_prompts_task ON prompts(task_type);
CREATE INDEX IF NOT EXISTS idx_prompts_ts ON prompts(timestamp DESC);

-- Hierarchical memory documents (MemPalace Wing/Room/Hall pattern)
CREATE TABLE IF NOT EXISTS documents (
    id          TEXT PRIMARY KEY,
    content     TEXT NOT NULL,
    wing        TEXT NOT NULL,
    room        TEXT NOT NULL,
    hall        TEXT NOT NULL,
    source      TEXT,
    importance  REAL DEFAULT 0.5,
    filed_at    TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    source_file TEXT
);

CREATE TABLE IF NOT EXISTS decisions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    topic         TEXT NOT NULL,
    category      TEXT DEFAULT 'general' CHECK (category IN (
        'architecture','convention','tool','process','general'
    )),
    decision      TEXT NOT NULL,
    rationale     TEXT,
    status        TEXT DEFAULT 'active' CHECK (status IN ('active','superseded','archived')),
    superseded_by INTEGER REFERENCES decisions(id),
    confidence    REAL DEFAULT 1.0 CHECK (confidence BETWEEN 0.0 AND 1.0),
    importance    REAL DEFAULT 0.7,
    source_doc    TEXT REFERENCES documents(id)
);

CREATE INDEX IF NOT EXISTS idx_decisions_status ON decisions(status);
CREATE INDEX IF NOT EXISTS idx_decisions_topic ON decisions(topic);
CREATE INDEX IF NOT EXISTS idx_decisions_category ON decisions(category);

CREATE TABLE IF NOT EXISTS entities (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT UNIQUE NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('person','service','tool','project','other')),
    code       TEXT,
    properties TEXT,
    first_seen TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    last_seen  TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS facts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    subject       TEXT NOT NULL,
    predicate     TEXT NOT NULL,
    object        TEXT NOT NULL,
    valid_from    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    valid_to      TEXT,
    confidence    REAL DEFAULT 1.0 CHECK (confidence BETWEEN 0.0 AND 1.0),
    source_doc    TEXT REFERENCES documents(id)
);

CREATE INDEX IF NOT EXISTS idx_facts_subject ON facts(subject);
CREATE INDEX IF NOT EXISTS idx_facts_validity ON facts(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS patterns (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    task_type     TEXT NOT NULL,
    pattern       TEXT NOT NULL,
    wing          TEXT,
    room          TEXT,
    hit_count     INTEGER DEFAULT 1,
    last_used     TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    effectiveness REAL DEFAULT 0.5 CHECK (effectiveness BETWEEN 0.0 AND 1.0),
    UNIQUE(task_type, pattern)
);

CREATE INDEX IF NOT EXISTS idx_patterns_type ON patterns(task_type);
CREATE INDEX IF NOT EXISTS idx_patterns_eff ON patterns(effectiveness DESC);

CREATE TABLE IF NOT EXISTS plans (
    id           TEXT PRIMARY KEY,
    timestamp    TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    title        TEXT NOT NULL,
    task_type    TEXT,
    size         TEXT CHECK (size IN ('medium','big')),
    status       TEXT DEFAULT 'active' CHECK (status IN ('active','completed','cancelled')),
    steps_json   TEXT NOT NULL,
    total_steps  INTEGER,
    current_step INTEGER DEFAULT 0,
    intent_json  TEXT
);

CREATE TABLE IF NOT EXISTS context_snapshots (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    label     TEXT,
    data_json TEXT NOT NULL,
    tokens    INTEGER
);

CREATE TABLE IF NOT EXISTS skill_meta (
    file_path    TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    trigger      TEXT CHECK (trigger IN ('build','update','memory','manual')),
    content_hash TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS decisions_fts USING fts5(
    topic, decision, rationale,
    content=decisions, content_rowid=id
);

CREATE TRIGGER IF NOT EXISTS decisions_ai AFTER INSERT ON decisions BEGIN
    INSERT INTO decisions_fts(rowid, topic, decision, rationale)
    VALUES (new.id, new.topic, new.decision, new.rationale);
END;

CREATE TRIGGER IF NOT EXISTS decisions_ad AFTER DELETE ON decisions BEGIN
    INSERT INTO decisions_fts(decisions_fts, rowid, topic, decision, rationale)
    VALUES ('delete', old.id, old.topic, old.decision, old.rationale);
END;

CREATE TRIGGER IF NOT EXISTS decisions_au AFTER UPDATE ON decisions BEGIN
    INSERT INTO decisions_fts(decisions_fts, rowid, topic, decision, rationale)
    VALUES ('delete', old.id, old.topic, old.decision, old.rationale);
    INSERT INTO decisions_fts(rowid, topic, decision, rationale)
    VALUES (new.id, new.topic, new.decision, new.rationale);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS facts_fts USING fts5(
    subject, predicate, object,
    content=facts, content_rowid=id
);

CREATE TRIGGER IF NOT EXISTS facts_ai AFTER INSERT ON facts BEGIN
    INSERT INTO facts_fts(rowid, subject, predicate, object)
    VALUES (new.id, new.subject, new.predicate, new.object);
END;

CREATE TRIGGER IF NOT EXISTS facts_ad AFTER DELETE ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, subject, predicate, object)
    VALUES ('delete', old.id, old.subject, old.predicate, old.object);
END;

CREATE TRIGGER IF NOT EXISTS facts_au AFTER UPDATE ON facts BEGIN
    INSERT INTO facts_fts(facts_fts, rowid, subject, predicate, object)
    VALUES ('delete', old.id, old.subject, old.predicate, old.object);
    INSERT INTO facts_fts(rowid, subject, predicate, object)
    VALUES (new.id, new.subject, new.predicate, new.object);
END;

-- Session wiki pages (llm-wiki pattern)
CREATE TABLE IF NOT EXISTS wiki_pages (
    slug         TEXT PRIMARY KEY,
    namespace    TEXT NOT NULL,
    title        TEXT NOT NULL,
    content      TEXT NOT NULL,
    sources      TEXT,
    last_updated TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    freshness    TEXT DEFAULT 'unknown'
);

-- Documents FTS (MemPalace Wing/Room/Hall search)
CREATE VIRTUAL TABLE IF NOT EXISTS documents_fts USING fts5(
    content, wing, room, hall,
    content=documents
);

CREATE TRIGGER IF NOT EXISTS documents_ai AFTER INSERT ON documents BEGIN
    INSERT INTO documents_fts(rowid, content, wing, room, hall)
    VALUES (new.rowid, new.content, new.wing, new.room, new.hall);
END;

CREATE TRIGGER IF NOT EXISTS documents_ad AFTER DELETE ON documents BEGIN
    INSERT INTO documents_fts(documents_fts, rowid, content, wing, room, hall)
    VALUES ('delete', old.rowid, old.content, old.wing, old.room, old.hall);
END;

-- Wiki pages FTS
CREATE VIRTUAL TABLE IF NOT EXISTS wiki_pages_fts USING fts5(
    title, content, namespace,
    content=wiki_pages
);

CREATE TRIGGER IF NOT EXISTS wiki_ai AFTER INSERT ON wiki_pages BEGIN
    INSERT INTO wiki_pages_fts(rowid, title, content, namespace)
    VALUES (new.rowid, new.title, new.content, new.namespace);
END;

CREATE TRIGGER IF NOT EXISTS wiki_ad AFTER DELETE ON wiki_pages BEGIN
    INSERT INTO wiki_pages_fts(wiki_pages_fts, rowid, title, content, namespace)
    VALUES ('delete', old.rowid, old.title, old.content, old.namespace);
END;
"""


@dataclass
class Decision:
    id: int
    timestamp: str
    topic: str
    category: str
    decision: str
    rationale: str | None
    status: str
    superseded_by: int | None
    confidence: float
    importance: float = 0.7
    source_doc: str | None = None


@dataclass
class Entity:
    id: int
    name: str
    kind: str
    properties: dict | None
    first_seen: str
    last_seen: str


@dataclass
class Fact:
    id: int
    subject: str
    predicate: str
    object: str
    valid_from: str
    valid_to: str | None
    confidence: float
    source_doc: str | None


@dataclass
class Pattern:
    id: int
    task_type: str
    pattern: str
    wing: str | None
    room: str | None
    hit_count: int
    last_used: str
    effectiveness: float


@dataclass
class PromptRecord:
    id: int
    timestamp: str
    session_id: str | None
    task_type: str | None
    user_input: str
    outcome: str
    outcome_note: str | None


class MemoryStore:
    """SQLite-backed workspace memory with full CRUD for all memory types."""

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
        existing = self.conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        if existing is None or existing < SCHEMA_VERSION:
            self.conn.execute(
                "INSERT OR REPLACE INTO schema_version (version) VALUES (?)",
                (SCHEMA_VERSION,),
            )
            self.conn.commit()

    def close(self) -> None:
        if self._conn:
            self._conn.close()
            self._conn = None

    # --- Prompt Logging ---

    def log_prompt(
        self,
        user_input: str,
        session_id: str | None = None,
        task_type: str | None = None,
        intent_json: str | None = None,
        files_touched: list[str] | None = None,
        nodes_involved: list[str] | None = None,
        plan_id: str | None = None,
    ) -> int:
        cursor = self.conn.execute(
            """INSERT INTO prompts (user_input, session_id, task_type, intent_json,
                   files_touched, nodes_involved, plan_id)
               VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_input, session_id, task_type, intent_json,
                json.dumps(files_touched) if files_touched else None,
                json.dumps(nodes_involved) if nodes_involved else None,
                plan_id,
            ),
        )
        self.conn.commit()
        return cursor.lastrowid or 0

    def update_prompt_outcome(self, prompt_id: int, outcome: str, note: str | None = None) -> None:
        self.conn.execute(
            "UPDATE prompts SET outcome = ?, outcome_note = ? WHERE id = ?",
            (outcome, note, prompt_id),
        )
        self.conn.commit()

    def get_recent_prompts(self, limit: int = 10) -> list[PromptRecord]:
        rows = self.conn.execute(
            "SELECT id, timestamp, session_id, task_type, user_input, outcome, outcome_note FROM prompts ORDER BY timestamp DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [
            PromptRecord(
                id=r["id"], timestamp=r["timestamp"], session_id=r["session_id"],
                task_type=r["task_type"], user_input=r["user_input"],
                outcome=r["outcome"], outcome_note=r["outcome_note"],
            )
            for r in rows
        ]

    def get_recent_prompts_about(self, targets: list[str], limit: int = 3) -> list[PromptRecord]:
        """Get recent prompts that touched any of the given targets."""
        if not targets:
            return []
        # Search in nodes_involved JSON
        conditions = " OR ".join(["nodes_involved LIKE ?"] * len(targets))
        params = [f"%{t}%" for t in targets]
        rows = self.conn.execute(
            f"SELECT id, timestamp, session_id, task_type, user_input, outcome, outcome_note FROM prompts WHERE {conditions} ORDER BY timestamp DESC LIMIT ?",
            params + [limit],
        ).fetchall()
        return [
            PromptRecord(
                id=r["id"], timestamp=r["timestamp"], session_id=r["session_id"],
                task_type=r["task_type"], user_input=r["user_input"],
                outcome=r["outcome"], outcome_note=r["outcome_note"],
            )
            for r in rows
        ]

    def get_prompt_count_since_last_regen(self) -> int:
        """Count prompts since the last skill regeneration."""
        last_regen = self.conn.execute(
            "SELECT MAX(generated_at) FROM skill_meta WHERE trigger = 'memory'"
        ).fetchone()[0]
        if last_regen:
            return self.conn.execute(
                "SELECT COUNT(*) FROM prompts WHERE timestamp > ?", (last_regen,)
            ).fetchone()[0]
        return self.conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0]

    # --- Decisions ---

    def store_decision(
        self,
        topic: str,
        decision: str,
        category: str = "general",
        rationale: str | None = None,
        confidence: float = 1.0,
        importance: float = 0.7,
        source_doc: str | None = None,
    ) -> int:
        cursor = self.conn.execute(
            """INSERT INTO decisions (topic, category, decision, rationale, confidence, importance, source_doc)
               VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (topic, category, decision, rationale, confidence, importance, source_doc),
        )
        self.conn.commit()
        return cursor.lastrowid or 0

    def get_active_decisions(
        self,
        categories: list[str] | None = None,
        limit: int = 10,
    ) -> list[Decision]:
        if categories:
            placeholders = ",".join("?" * len(categories))
            rows = self.conn.execute(
                f"""SELECT * FROM decisions
                    WHERE status = 'active' AND category IN ({placeholders})
                    ORDER BY timestamp DESC LIMIT ?
                """,
                categories + [limit],
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM decisions WHERE status = 'active' ORDER BY timestamp DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_decision(r) for r in rows]

    def find_decision_by_topic(self, topic: str) -> Decision | None:
        row = self.conn.execute(
            "SELECT * FROM decisions WHERE topic = ? AND status = 'active' ORDER BY timestamp DESC LIMIT 1",
            (topic,),
        ).fetchone()
        return self._row_to_decision(row) if row else None

    def supersede_decision(self, old_id: int, new_decision_id: int | None = None) -> None:
        self.conn.execute(
            "UPDATE decisions SET status = 'superseded', superseded_by = ? WHERE id = ?",
            (new_decision_id, old_id),
        )
        self.conn.commit()

    def search_decisions(self, query: str, limit: int = 10) -> list[Decision]:
        fts_query = " OR ".join(f'"{term}"' for term in query.split() if term)
        if not fts_query:
            return []
        rows = self.conn.execute(
            """SELECT d.* FROM decisions d
               JOIN decisions_fts f ON d.id = f.rowid
               WHERE decisions_fts MATCH ?
               ORDER BY rank LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
        return [self._row_to_decision(r) for r in rows]

    def _row_to_decision(self, row: sqlite3.Row) -> Decision:
        return Decision(
            id=row["id"], timestamp=row["timestamp"], topic=row["topic"],
            category=row["category"], decision=row["decision"],
            rationale=row["rationale"], status=row["status"],
            superseded_by=row["superseded_by"],
            confidence=row["confidence"],
            importance=row["importance"] if "importance" in row.keys() else 0.7,
            source_doc=row["source_doc"] if "source_doc" in row.keys() else None,
        )

    # --- Entities ---

    def upsert_entity(
        self,
        name: str,
        kind: str,
        properties: dict | None = None,
    ) -> int:
        cursor = self.conn.execute(
            """INSERT INTO entities (name, kind, properties)
               VALUES (?, ?, ?)
               ON CONFLICT(name) DO UPDATE SET
                   kind=excluded.kind,
                   properties=excluded.properties,
                   last_seen=strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
            """,
            (name, kind, json.dumps(properties) if properties else None),
        )
        self.conn.commit()
        return cursor.lastrowid or 0

    def get_entities(self, kind: str | None = None) -> list[Entity]:
        if kind:
            rows = self.conn.execute(
                "SELECT * FROM entities WHERE kind = ? ORDER BY last_seen DESC", (kind,)
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM entities ORDER BY last_seen DESC").fetchall()
        return [
            Entity(
                id=r["id"], name=r["name"], kind=r["kind"],
                properties=json.loads(r["properties"]) if r["properties"] else None,
                first_seen=r["first_seen"], last_seen=r["last_seen"],
            )
            for r in rows
        ]

    # --- Facts ---

    def store_fact(
        self,
        subject: str,
        predicate: str,
        object: str,
        confidence: float = 1.0,
        source_doc: str | None = None,
    ) -> int:
        cursor = self.conn.execute(
            """INSERT INTO facts (subject, predicate, object, confidence, source_doc)
               VALUES (?, ?, ?, ?, ?)
            """,
            (subject, predicate, object, confidence, source_doc),
        )
        self.conn.commit()
        return cursor.lastrowid or 0

    def invalidate_fact(self, fact_id: int) -> None:
        self.conn.execute(
            "UPDATE facts SET valid_to = strftime('%Y-%m-%dT%H:%M:%SZ', 'now') WHERE id = ? AND valid_to IS NULL",
            (fact_id,),
        )
        self.conn.commit()

    def find_fact(self, subject: str, predicate: str) -> Fact | None:
        row = self.conn.execute(
            """SELECT * FROM facts
               WHERE subject = ? AND predicate = ? AND valid_to IS NULL
               ORDER BY valid_from DESC LIMIT 1
            """,
            (subject, predicate),
        ).fetchone()
        return self._row_to_fact(row) if row else None

    def get_current_facts(self, subject: str | None = None) -> list[Fact]:
        if subject:
            rows = self.conn.execute(
                """SELECT * FROM facts WHERE subject = ? AND valid_to IS NULL
                   ORDER BY valid_from DESC
                """,
                (subject,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM facts WHERE valid_to IS NULL ORDER BY valid_from DESC"
            ).fetchall()
        return [self._row_to_fact(r) for r in rows]

    def search_facts(self, query: str, limit: int = 10) -> list[Fact]:
        fts_query = " OR ".join(f'"{term}"' for term in query.split() if term)
        if not fts_query:
            return []
        rows = self.conn.execute(
            """SELECT f.* FROM facts f
               JOIN facts_fts ff ON f.id = ff.rowid
               WHERE facts_fts MATCH ?
               ORDER BY rank LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
        return [self._row_to_fact(r) for r in rows]

    def _row_to_fact(self, row: sqlite3.Row) -> Fact:
        return Fact(
            id=row["id"], subject=row["subject"], predicate=row["predicate"],
            object=row["object"], valid_from=row["valid_from"],
            valid_to=row["valid_to"], confidence=row["confidence"],
            source_doc=row["source_doc"] if "source_doc" in row.keys() else None,
        )

    # --- Patterns ---

    def store_pattern(
        self,
        task_type: str,
        pattern: str,
        wing: str | None = None,
        room: str | None = None,
        effectiveness: float = 0.5,
    ) -> int:
        cursor = self.conn.execute(
            """INSERT INTO patterns (task_type, pattern, wing, room, effectiveness)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(task_type, pattern) DO UPDATE SET
                   hit_count = patterns.hit_count + 1,
                   last_used = strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
                   wing = COALESCE(excluded.wing, patterns.wing),
                   room = COALESCE(excluded.room, patterns.room)
            """,
            (task_type, pattern, wing, room, effectiveness),
        )
        self.conn.commit()
        return cursor.lastrowid or 0

    def get_patterns(
        self,
        task_type: str | None = None,
        min_effectiveness: float = 0.0,
        limit: int = 10,
    ) -> list[Pattern]:
        if task_type:
            rows = self.conn.execute(
                """SELECT * FROM patterns
                   WHERE task_type = ? AND effectiveness >= ?
                   ORDER BY effectiveness DESC LIMIT ?
                """,
                (task_type, min_effectiveness, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """SELECT * FROM patterns
                   WHERE effectiveness >= ?
                   ORDER BY effectiveness DESC LIMIT ?
                """,
                (min_effectiveness, limit),
            ).fetchall()
        return [
            Pattern(
                id=r["id"], task_type=r["task_type"], pattern=r["pattern"],
                wing=r["wing"], room=r["room"], hit_count=r["hit_count"],
                last_used=r["last_used"], effectiveness=r["effectiveness"],
            )
            for r in rows
        ]

    def update_pattern(self, pattern_id: int, effectiveness: float, hit_count: int) -> None:
        self.conn.execute(
            """UPDATE patterns SET effectiveness = ?, hit_count = ?,
                   last_used = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
               WHERE id = ?
            """,
            (effectiveness, hit_count, pattern_id),
        )
        self.conn.commit()

    def archive_pattern(self, pattern_id: int) -> None:
        self.conn.execute("DELETE FROM patterns WHERE id = ?", (pattern_id,))
        self.conn.commit()

    # --- Plans ---

    def create_plan(
        self,
        title: str,
        steps: list[dict],
        task_type: str | None = None,
        size: str = "medium",
        intent_json: str | None = None,
    ) -> str:
        plan_id = str(uuid.uuid4())
        self.conn.execute(
            """INSERT INTO plans (id, title, task_type, size, steps_json, total_steps, intent_json)
               VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (plan_id, title, task_type, size, json.dumps(steps), len(steps), intent_json),
        )
        self.conn.commit()
        return plan_id

    def get_plan(self, plan_id: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
        if row:
            return {
                "id": row["id"], "title": row["title"],
                "task_type": row["task_type"], "size": row["size"],
                "status": row["status"],
                "steps": json.loads(row["steps_json"]),
                "total_steps": row["total_steps"],
                "current_step": row["current_step"],
            }
        return None

    def advance_plan_step(self, plan_id: str) -> None:
        self.conn.execute(
            "UPDATE plans SET current_step = current_step + 1 WHERE id = ?",
            (plan_id,),
        )
        self.conn.commit()

    def complete_plan(self, plan_id: str) -> None:
        self.conn.execute(
            "UPDATE plans SET status = 'completed' WHERE id = ?", (plan_id,)
        )
        self.conn.commit()

    # --- Skill Metadata ---

    def upsert_skill_meta(
        self,
        file_path: str,
        trigger: str = "build",
        content_hash: str | None = None,
    ) -> None:
        self.conn.execute(
            """INSERT INTO skill_meta (file_path, generated_at, trigger, content_hash)
               VALUES (?, strftime('%Y-%m-%dT%H:%M:%SZ', 'now'), ?, ?)
               ON CONFLICT(file_path) DO UPDATE SET
                   generated_at=strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
                   trigger=excluded.trigger,
                   content_hash=excluded.content_hash
            """,
            (file_path, trigger, content_hash),
        )
        self.conn.commit()

    # --- Full-text Search ---

    def search_fts(self, query: str, limit: int = 10) -> list[dict]:
        """Search across all FTS indexes: decisions, facts, documents, wiki pages.

        F3: Extended to include documents_fts and wiki_pages_fts so that
        deep search (L3) covers verbatim storage (MemPalace §2.4) and
        wiki pages (llm-wiki pattern).
        """
        results = []
        fts_query = " OR ".join(f'"{term}"' for term in query.split() if term)
        if not fts_query:
            return results

        per_type_limit = max(2, limit // 4)

        # Search decisions
        for d in self.search_decisions(query, limit=per_type_limit):
            results.append({
                "type": "decision", "id": d.id,
                "text": d.decision, "topic": d.topic,
                "score": d.confidence,
            })

        # Search facts
        for f in self.search_facts(query, limit=per_type_limit):
            results.append({
                "type": "fact", "id": f.id,
                "text": f"{f.subject} {f.predicate} {f.object}",
                "score": f.confidence,
            })

        # F3: Search documents (Palace Drawers — verbatim storage)
        try:
            doc_rows = self.conn.execute(
                """SELECT d.id, d.content, d.wing, d.room, d.importance
                   FROM documents d
                   JOIN documents_fts f ON d.rowid = f.rowid
                   WHERE documents_fts MATCH ?
                   ORDER BY d.importance DESC
                   LIMIT ?""",
                (fts_query, per_type_limit),
            ).fetchall()
            for r in doc_rows:
                results.append({
                    "type": "document", "id": r["id"],
                    "text": r["content"][:200], "topic": r["room"],
                    "score": r["importance"],
                })
        except sqlite3.OperationalError:
            pass  # FTS table may not exist in older schema versions

        # F3: Search wiki pages (llm-wiki pattern)
        try:
            wiki_rows = self.conn.execute(
                """SELECT w.slug, w.title, w.content
                   FROM wiki_pages w
                   JOIN wiki_pages_fts f ON w.rowid = f.rowid
                   WHERE wiki_pages_fts MATCH ?
                   LIMIT ?""",
                (fts_query, per_type_limit),
            ).fetchall()
            for r in wiki_rows:
                results.append({
                    "type": "wiki", "id": r["slug"],
                    "text": f"{r['title']}: {r['content'][:150]}",
                    "score": 0.7,
                })
        except sqlite3.OperationalError:
            pass  # FTS table may not exist in older schema versions

        return results[:limit]

    # --- Documents (Palace Drawers) ---

    def store_document(
        self,
        content: str,
        wing: str,
        room: str,
        hall: str,
        source: str = "mcp",
        importance: float = 0.5,
        source_file: str | None = None,
    ) -> str:
        """Store verbatim content with palace metadata. Returns doc_id."""
        doc_id = str(uuid.uuid4())
        self.conn.execute(
            """INSERT INTO documents (id, content, wing, room, hall, source, importance, source_file)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (doc_id, content, wing, room, hall, source, importance, source_file),
        )
        self.conn.commit()
        return doc_id

    def get_documents(
        self,
        wing: str | None = None,
        room: str | None = None,
        hall: str | None = None,
        min_importance: float = 0.0,
        limit: int = 20,
    ) -> list[dict]:
        """Query documents with hierarchical filtering (+34pp recall gain)."""
        conditions = ["importance >= ?"]
        params: list = [min_importance]

        if wing:
            conditions.append("wing = ?")
            params.append(wing)
        if room:
            conditions.append("room = ?")
            params.append(room)
        if hall:
            conditions.append("hall = ?")
            params.append(hall)

        where = " AND ".join(conditions)
        params.append(limit)

        rows = self.conn.execute(
            f"SELECT * FROM documents WHERE {where} ORDER BY importance DESC, filed_at DESC LIMIT ?",
            params,
        ).fetchall()
        return [
            {"id": r["id"], "content": r["content"], "wing": r["wing"],
             "room": r["room"], "hall": r["hall"], "importance": r["importance"],
             "filed_at": r["filed_at"]}
            for r in rows
        ]

    def search_documents(self, query: str, wing: str | None = None, room: str | None = None, limit: int = 10) -> list[dict]:
        """FTS5 search within wing/room scope."""
        fts_query = " OR ".join(f'"{t}"' for t in query.split() if len(t) > 1)
        if not fts_query:
            return []

        # FTS search then post-filter by wing/room
        rows = self.conn.execute(
            """SELECT d.* FROM documents d
               JOIN documents_fts f ON d.rowid = f.rowid
               WHERE documents_fts MATCH ?
               ORDER BY rank LIMIT ?
            """,
            (fts_query, limit * 3),
        ).fetchall()

        results = []
        for r in rows:
            if wing and r["wing"] != wing:
                continue
            if room and r["room"] != room:
                continue
            results.append({
                "id": r["id"], "content": r["content"], "wing": r["wing"],
                "room": r["room"], "hall": r["hall"], "importance": r["importance"],
            })
            if len(results) >= limit:
                break
        return results

    def update_document_importance(self, doc_id: str, importance: float) -> None:
        self.conn.execute("UPDATE documents SET importance = ? WHERE id = ?", (importance, doc_id))
        self.conn.commit()

    # --- Temporal KG (as_of queries + timeline) ---

    def query_facts_as_of(self, subject: str, as_of: str | None = None) -> list[Fact]:
        """Get facts true at a specific point in time.

        If as_of is None, returns currently-true facts.
        If provided: valid_from <= as_of AND (valid_to IS NULL OR valid_to >= as_of)
        """
        if as_of:
            rows = self.conn.execute(
                """SELECT * FROM facts
                   WHERE subject = ?
                     AND valid_from <= ?
                     AND (valid_to IS NULL OR valid_to >= ?)
                   ORDER BY valid_from DESC
                """,
                (subject, as_of, as_of),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM facts WHERE subject = ? AND valid_to IS NULL ORDER BY valid_from DESC",
                (subject,),
            ).fetchall()
        return [self._row_to_fact(r) for r in rows]

    def get_fact_timeline(self, subject: str) -> list[dict]:
        """Chronological fact story — all facts including invalidated ones."""
        rows = self.conn.execute(
            "SELECT * FROM facts WHERE subject = ? ORDER BY valid_from ASC",
            (subject,),
        ).fetchall()
        return [
            {"subject": r["subject"], "predicate": r["predicate"], "object": r["object"],
             "valid_from": r["valid_from"], "valid_to": r["valid_to"],
             "confidence": r["confidence"]}
            for r in rows
        ]

    def store_fact_with_invalidation(
        self,
        subject: str,
        predicate: str,
        object: str,
        confidence: float = 1.0,
    ) -> int:
        """Smart upsert: auto-invalidate existing fact with same subject+predicate before inserting new."""
        existing = self.find_fact(subject, predicate)
        if existing and existing.object != object:
            self.invalidate_fact(existing.id)
        return self.store_fact(subject, predicate, object, confidence)

    # --- Wiki Pages ---

    def upsert_wiki_page(
        self,
        slug: str,
        namespace: str,
        title: str,
        content: str,
        sources: list[str] | None = None,
    ) -> None:
        from locapb.memory.hierarchy import compute_freshness
        freshness = compute_freshness(None)  # new page = fresh

        self.conn.execute(
            """INSERT INTO wiki_pages (slug, namespace, title, content, sources, freshness)
               VALUES (?, ?, ?, ?, ?, ?)
               ON CONFLICT(slug) DO UPDATE SET
                   title=excluded.title, content=excluded.content,
                   sources=excluded.sources,
                   last_updated=strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
                   freshness=excluded.freshness
            """,
            (slug, namespace, title, content, json.dumps(sources) if sources else None, freshness),
        )
        self.conn.commit()

    def get_wiki_page(self, slug: str) -> dict | None:
        row = self.conn.execute("SELECT * FROM wiki_pages WHERE slug = ?", (slug,)).fetchone()
        if row:
            return {
                "slug": row["slug"], "namespace": row["namespace"], "title": row["title"],
                "content": row["content"], "freshness": row["freshness"],
                "last_updated": row["last_updated"],
            }
        return None

    def list_wiki_pages(self, namespace: str | None = None) -> list[dict]:
        if namespace:
            rows = self.conn.execute(
                "SELECT slug, namespace, title, freshness, last_updated FROM wiki_pages WHERE namespace = ? ORDER BY last_updated DESC",
                (namespace,),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT slug, namespace, title, freshness, last_updated FROM wiki_pages ORDER BY last_updated DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def search_wiki(self, query: str, limit: int = 10) -> list[dict]:
        fts_query = " OR ".join(f'"{t}"' for t in query.split() if len(t) > 1)
        if not fts_query:
            return []
        rows = self.conn.execute(
            """SELECT w.* FROM wiki_pages w
               JOIN wiki_pages_fts f ON w.rowid = f.rowid
               WHERE wiki_pages_fts MATCH ?
               ORDER BY rank LIMIT ?
            """,
            (fts_query, limit),
        ).fetchall()
        return [
            {"slug": r["slug"], "title": r["title"], "namespace": r["namespace"],
             "freshness": r["freshness"]}
            for r in rows
        ]

    # --- Statistics ---

    def get_stats(self) -> dict[str, Any]:
        return {
            "total_prompts": self.conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0],
            "total_decisions": self.conn.execute("SELECT COUNT(*) FROM decisions WHERE status = 'active'").fetchone()[0],
            "total_entities": self.conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
            "total_facts": self.conn.execute("SELECT COUNT(*) FROM facts WHERE valid_to IS NULL").fetchone()[0],
            "total_patterns": self.conn.execute("SELECT COUNT(*) FROM patterns").fetchone()[0],
            "total_documents": self.conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0],
            "total_wiki_pages": self.conn.execute("SELECT COUNT(*) FROM wiki_pages").fetchone()[0],
            "active_plans": self.conn.execute("SELECT COUNT(*) FROM plans WHERE status = 'active'").fetchone()[0],
        }
