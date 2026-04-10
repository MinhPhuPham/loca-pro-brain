"""SQLite-backed workspace memory storage. Stores decisions, facts, patterns, entities, prompts, plans."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1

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
    source_prompt INTEGER REFERENCES prompts(id),
    confidence    REAL DEFAULT 1.0 CHECK (confidence BETWEEN 0.0 AND 1.0)
);

CREATE INDEX IF NOT EXISTS idx_decisions_status ON decisions(status);
CREATE INDEX IF NOT EXISTS idx_decisions_topic ON decisions(topic);
CREATE INDEX IF NOT EXISTS idx_decisions_category ON decisions(category);

CREATE TABLE IF NOT EXISTS entities (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT UNIQUE NOT NULL,
    kind       TEXT NOT NULL CHECK (kind IN ('person','service','tool','project','other')),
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
    source_prompt INTEGER REFERENCES prompts(id)
);

CREATE INDEX IF NOT EXISTS idx_facts_subject ON facts(subject);
CREATE INDEX IF NOT EXISTS idx_facts_validity ON facts(valid_from, valid_to);

CREATE TABLE IF NOT EXISTS patterns (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    task_type     TEXT NOT NULL,
    pattern       TEXT NOT NULL,
    context_scope TEXT,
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
    source_prompt: int | None
    confidence: float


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
    source_prompt: int | None


@dataclass
class Pattern:
    id: int
    task_type: str
    pattern: str
    context_scope: str | None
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
        source_prompt: int | None = None,
        confidence: float = 1.0,
    ) -> int:
        cursor = self.conn.execute(
            """INSERT INTO decisions (topic, category, decision, rationale, source_prompt, confidence)
               VALUES (?, ?, ?, ?, ?, ?)
            """,
            (topic, category, decision, rationale, source_prompt, confidence),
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
            superseded_by=row["superseded_by"], source_prompt=row["source_prompt"],
            confidence=row["confidence"],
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
        source_prompt: int | None = None,
    ) -> int:
        cursor = self.conn.execute(
            """INSERT INTO facts (subject, predicate, object, confidence, source_prompt)
               VALUES (?, ?, ?, ?, ?)
            """,
            (subject, predicate, object, confidence, source_prompt),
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
            source_prompt=row["source_prompt"],
        )

    # --- Patterns ---

    def store_pattern(
        self,
        task_type: str,
        pattern: str,
        context_scope: str | None = None,
        effectiveness: float = 0.5,
    ) -> int:
        cursor = self.conn.execute(
            """INSERT INTO patterns (task_type, pattern, context_scope, effectiveness)
               VALUES (?, ?, ?, ?)
               ON CONFLICT(task_type, pattern) DO UPDATE SET
                   hit_count = patterns.hit_count + 1,
                   last_used = strftime('%Y-%m-%dT%H:%M:%SZ', 'now'),
                   context_scope = COALESCE(excluded.context_scope, patterns.context_scope)
            """,
            (task_type, pattern, context_scope, effectiveness),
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
                context_scope=r["context_scope"], hit_count=r["hit_count"],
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
        """Search across decisions and facts FTS indexes."""
        results = []
        fts_query = " OR ".join(f'"{term}"' for term in query.split() if term)
        if not fts_query:
            return results

        # Search decisions
        for d in self.search_decisions(query, limit=limit // 2):
            results.append({
                "type": "decision", "id": d.id,
                "text": d.decision, "topic": d.topic,
                "score": d.confidence,
            })

        # Search facts
        for f in self.search_facts(query, limit=limit // 2):
            results.append({
                "type": "fact", "id": f.id,
                "text": f"{f.subject} {f.predicate} {f.object}",
                "score": f.confidence,
            })

        return results

    # --- Statistics ---

    def get_stats(self) -> dict[str, Any]:
        return {
            "total_prompts": self.conn.execute("SELECT COUNT(*) FROM prompts").fetchone()[0],
            "total_decisions": self.conn.execute("SELECT COUNT(*) FROM decisions WHERE status = 'active'").fetchone()[0],
            "total_entities": self.conn.execute("SELECT COUNT(*) FROM entities").fetchone()[0],
            "total_facts": self.conn.execute("SELECT COUNT(*) FROM facts WHERE valid_to IS NULL").fetchone()[0],
            "total_patterns": self.conn.execute("SELECT COUNT(*) FROM patterns").fetchone()[0],
            "active_plans": self.conn.execute("SELECT COUNT(*) FROM plans WHERE status = 'active'").fetchone()[0],
        }
