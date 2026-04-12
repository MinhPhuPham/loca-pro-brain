"""Vector backend abstraction. FTS5 default, ChromaDB optional."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass
class SearchResult:
    id: str
    document: str
    metadata: dict[str, Any]
    score: float


class VectorBackend(Protocol):
    """Protocol for vector search backends."""

    def upsert(self, id: str, document: str, metadata: dict[str, Any]) -> None: ...
    def search(self, query: str, filters: dict[str, Any] | None = None, top_k: int = 5) -> list[SearchResult]: ...
    def update_metadata(self, id: str, metadata: dict[str, Any]) -> None: ...
    def delete(self, id: str) -> None: ...


class FTS5Vectors:
    """FTS5-based vector backend using SQLite full-text search. Zero-dependency fallback."""

    def __init__(self, db_path: Path | str):
        import sqlite3

        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript("""
            CREATE TABLE IF NOT EXISTS documents (
                id       TEXT PRIMARY KEY,
                document TEXT NOT NULL,
                metadata TEXT
            );
            CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
                id, document,
                content=documents, content_rowid=rowid
            );
            CREATE TRIGGER IF NOT EXISTS docs_ai AFTER INSERT ON documents BEGIN
                INSERT INTO docs_fts(rowid, id, document)
                VALUES (new.rowid, new.id, new.document);
            END;
            CREATE TRIGGER IF NOT EXISTS docs_ad AFTER DELETE ON documents BEGIN
                INSERT INTO docs_fts(docs_fts, rowid, id, document)
                VALUES ('delete', old.rowid, old.id, old.document);
            END;
            CREATE TRIGGER IF NOT EXISTS docs_au AFTER UPDATE ON documents BEGIN
                INSERT INTO docs_fts(docs_fts, rowid, id, document)
                VALUES ('delete', old.rowid, old.id, old.document);
                INSERT INTO docs_fts(rowid, id, document)
                VALUES (new.rowid, new.id, new.document);
            END;
        """)

    def upsert(self, id: str, document: str, metadata: dict[str, Any]) -> None:
        import json

        self._conn.execute(
            """INSERT INTO documents (id, document, metadata) VALUES (?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET document=excluded.document, metadata=excluded.metadata
            """,
            (id, document, json.dumps(metadata)),
        )
        self._conn.commit()

    def search(self, query: str, filters: dict[str, Any] | None = None, top_k: int = 5) -> list[SearchResult]:
        import json
        import logging

        _logger = logging.getLogger(__name__)

        # Allow single-char terms for languages like "C", "Go", "R"
        fts_query = " OR ".join(f'"{term}"' for term in query.split() if len(term) >= 1)
        if not fts_query:
            return []

        rows = self._conn.execute(
            """SELECT d.id, d.document, d.metadata, rank
               FROM documents d
               JOIN docs_fts f ON d.rowid = f.rowid
               WHERE docs_fts MATCH ?
               ORDER BY rank
               LIMIT ?
            """,
            (fts_query, top_k * 3),  # Over-fetch for post-filtering
        ).fetchall()

        results = []
        for r in rows:
            try:
                meta = json.loads(r["metadata"]) if r["metadata"] else {}
            except (json.JSONDecodeError, TypeError):
                _logger.warning("Corrupt metadata for document %s, skipping", r["id"])
                continue

            # Apply filters — missing keys are treated as non-matching
            if filters:
                skip = False
                for key, val in filters.items():
                    meta_val = meta.get(key)
                    if isinstance(val, list):
                        if meta_val not in val:
                            skip = True
                            break
                    elif meta_val != val:
                        skip = True
                        break
                if skip:
                    continue

            results.append(SearchResult(
                id=r["id"],
                document=r["document"],
                metadata=meta,
                score=abs(r["rank"]) if r["rank"] else 0.5,
            ))

            if len(results) >= top_k:
                break

        return results

    def update_metadata(self, id: str, metadata: dict[str, Any]) -> None:
        import json

        existing = self._conn.execute(
            "SELECT metadata FROM documents WHERE id = ?", (id,)
        ).fetchone()
        if existing:
            current = json.loads(existing["metadata"]) if existing["metadata"] else {}
            current.update(metadata)
            self._conn.execute(
                "UPDATE documents SET metadata = ? WHERE id = ?",
                (json.dumps(current), id),
            )
            self._conn.commit()

    def delete(self, id: str) -> None:
        self._conn.execute("DELETE FROM documents WHERE id = ?", (id,))
        self._conn.commit()

    def close(self) -> None:
        self._conn.close()


def create_vector_backend(workspace_dir: Path, use_chromadb: bool = False) -> VectorBackend:
    """Factory: create the appropriate vector backend."""
    if use_chromadb:
        try:
            return _create_chromadb_backend(workspace_dir)
        except ImportError:
            pass  # Fall through to FTS5

    return FTS5Vectors(workspace_dir / "vectors" / "vectors.db")


def _create_chromadb_backend(workspace_dir: Path) -> VectorBackend:
    """Create ChromaDB backend. Requires: pip install locapb[vectors]"""
    import chromadb

    class ChromaDBVectors:
        def __init__(self, persist_dir: Path):
            self.client = chromadb.PersistentClient(path=str(persist_dir))
            self.collection = self.client.get_or_create_collection(
                name="locapb_memory",
                metadata={"hnsw:space": "cosine"},
            )

        def upsert(self, id: str, document: str, metadata: dict[str, Any]) -> None:
            self.collection.upsert(ids=[id], documents=[document], metadatas=[metadata])

        def search(self, query: str, filters: dict[str, Any] | None = None, top_k: int = 5) -> list[SearchResult]:
            where = {}
            if filters:
                for key, val in filters.items():
                    if isinstance(val, list):
                        where[key] = {"$in": val}
                    else:
                        where[key] = val

            results = self.collection.query(
                query_texts=[query],
                n_results=top_k,
                where=where if where else None,
            )

            output = []
            if results["ids"] and results["ids"][0]:
                for i, doc_id in enumerate(results["ids"][0]):
                    output.append(SearchResult(
                        id=doc_id,
                        document=results["documents"][0][i] if results["documents"] else "",
                        metadata=results["metadatas"][0][i] if results["metadatas"] else {},
                        score=1.0 - (results["distances"][0][i] if results["distances"] else 0.5),
                    ))
            return output

        def update_metadata(self, id: str, metadata: dict[str, Any]) -> None:
            existing = self.collection.get(ids=[id])
            if existing["ids"]:
                current = existing["metadatas"][0] if existing["metadatas"] else {}
                current.update(metadata)
                self.collection.update(ids=[id], metadatas=[current])

        def delete(self, id: str) -> None:
            self.collection.delete(ids=[id])

    return ChromaDBVectors(workspace_dir / "vectors")
