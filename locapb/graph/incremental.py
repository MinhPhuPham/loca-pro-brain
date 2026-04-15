"""Incremental graph building. Full build with SHA-256 skip + incremental via git diff."""

from __future__ import annotations

import fnmatch
import json
import logging
import subprocess
from pathlib import Path

from locapb.core.config import Config
from locapb.graph.languages import get_language_for_file
from locapb.graph.parser import ParseResult, compute_file_hash, parse_file
from locapb.graph.store import GraphStore

logger = logging.getLogger(__name__)


def _should_ignore(path: str, patterns: list[str]) -> bool:
    """Check if a path matches any ignore pattern."""
    for pattern in patterns:
        if fnmatch.fnmatch(path, pattern) or fnmatch.fnmatch(Path(path).name, pattern):
            return True
        # Check if any path component matches
        for part in Path(path).parts:
            if fnmatch.fnmatch(part, pattern):
                return True
    return False


def _load_locapbignore(repo_root: Path) -> list[str]:
    """Load .locapbignore patterns from the repo root."""
    ignore_file = repo_root / ".locapbignore"
    if ignore_file.exists():
        patterns = []
        for line in ignore_file.read_text().split("\n"):
            line = line.strip()
            if line and not line.startswith("#"):
                patterns.append(line.rstrip("/"))
        return patterns
    return []


def _collect_source_files(
    repo_root: Path,
    config: Config,
) -> list[Path]:
    """Collect all parseable source files in the repo."""
    files: list[Path] = []
    max_size = config.max_file_size_kb * 1024

    # Merge config ignore patterns with .locapbignore
    ignore_patterns = list(config.ignore_patterns)
    ignore_patterns.extend(_load_locapbignore(repo_root))

    for path in repo_root.rglob("*"):
        if not path.is_file():
            continue

        rel = str(path.relative_to(repo_root))
        if _should_ignore(rel, ignore_patterns):
            continue

        if path.stat().st_size > max_size:
            continue

        lang = get_language_for_file(rel)
        if lang is None:
            continue

        files.append(path)

    return files


def _store_parse_result(graph: GraphStore, result: ParseResult) -> None:
    """Store a ParseResult into the graph database."""
    for node in result.nodes:
        graph.upsert_node(
            qualified_name=node.qualified_name,
            kind=node.kind,
            name=node.name,
            file_path=node.file_path,
            line_start=node.line_start,
            line_end=node.line_end,
            file_hash=result.file_hash,
            params=node.params,
            return_type=node.return_type,
            modifiers=json.dumps(node.modifiers) if node.modifiers else None,
            extra=json.dumps({"docstring": node.docstring}) if node.docstring else None,
        )

    # Edge weights per kind (from graphify + unified spec)
    edge_weights = {
        "CALLS": 1.0, "INHERITS": 0.8, "IMPLEMENTS": 0.7,
        "DEPENDS_ON": 0.6, "IMPORTS_FROM": 0.5, "TESTED_BY": 0.4, "CONTAINS": 0.3,
    }

    for edge in result.edges:
        graph.upsert_edge(
            source_qualified=edge.source,
            target_qualified=edge.target,
            kind=edge.kind,
            line=edge.line,
            weight=edge_weights.get(edge.kind, 1.0),
        )

    graph.upsert_file_meta(
        file_path=result.file_path,
        hash=result.file_hash,
        language=result.language,
    )


def _parse_worker(file_path_str: str, repo_root_str: str) -> ParseResult | None:
    """Worker function for parallel parsing (must be top-level for pickle)."""
    try:
        return parse_file(Path(file_path_str), Path(repo_root_str))
    except Exception:
        return None


def full_build(
    repo_root: Path,
    graph: GraphStore,
    config: Config,
    force: bool = False,
    progress_callback: callable | None = None,
) -> dict:
    """Full graph build. Skips unchanged files unless force=True.

    Uses ProcessPoolExecutor for parallel parsing (3-5x speedup on large repos).
    SQLite writes stay single-threaded (SQLite is single-writer).

    Returns stats dict: {total_files, parsed, skipped, errors, nodes, edges}
    """
    import os
    from concurrent.futures import ProcessPoolExecutor, as_completed

    files = _collect_source_files(repo_root, config)
    total = len(files)
    parsed = 0
    skipped = 0
    errors = 0

    # Phase 1: Identify files that need parsing (SHA-256 check)
    to_parse: list[Path] = []
    for file_path in files:
        rel = str(file_path.relative_to(repo_root))
        if not force:
            current_hash = compute_file_hash(file_path)
            stored_hash = graph.get_file_hash(rel)
            if stored_hash == current_hash:
                skipped += 1
                continue
        to_parse.append(file_path)

    # Phase 2: Parse files in parallel (Tree-sitter is CPU-bound)
    results: list[ParseResult] = []
    max_workers = min(8, os.cpu_count() or 4)

    if len(to_parse) > 10 and max_workers > 1:
        # Parallel parsing for larger builds
        with ProcessPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(_parse_worker, str(fp), str(repo_root)): fp
                for fp in to_parse
            }
            for i, future in enumerate(as_completed(futures)):
                fp = futures[future]
                rel = str(fp.relative_to(repo_root))
                if progress_callback:
                    progress_callback(skipped + i + 1, total, rel)
                try:
                    result = future.result()
                    if result:
                        results.append(result)
                    else:
                        skipped += 1
                except Exception as e:
                    logger.warning("Error parsing %s: %s", rel, e)
                    errors += 1
    else:
        # Sequential for small builds (avoid pool overhead)
        for i, fp in enumerate(to_parse):
            rel = str(fp.relative_to(repo_root))
            if progress_callback:
                progress_callback(skipped + i + 1, total, rel)
            try:
                result = parse_file(fp, repo_root)
                if result:
                    results.append(result)
                else:
                    skipped += 1
            except Exception as e:
                logger.warning("Error parsing %s: %s", rel, e)
                errors += 1

    # Phase 3: Store results (SQLite writes are single-threaded)
    for result in results:
        graph.delete_nodes_by_file(result.file_path)
        _store_parse_result(graph, result)
        parsed += 1

    graph.commit()

    stats = graph.get_stats()
    return {
        "total_files": total,
        "parsed": parsed,
        "skipped": skipped,
        "errors": errors,
        "total_nodes": stats["total_nodes"],
        "total_edges": stats["total_edges"],
    }


def _find_dependents(graph: GraphStore, changed_files: list[str], max_depth: int = 2, max_files: int = 500) -> list[str]:
    """Find files that depend on changed files (CRG pattern).

    When payment.py changes, files that import payment.py need re-parsing too.
    Uses 2-hop reverse BFS on IMPORTS_FROM, CALLS, and INHERITS edges.
    """
    dependents: set[str] = set()
    queue = list(changed_files)
    seen = set(changed_files)
    depth = 0

    while queue and depth < max_depth and len(dependents) < max_files:
        next_queue: list[str] = []
        for file_path in queue:
            # Find files that import from this file
            # The edge target matches the file stem (e.g., "locapb.graph.store" for store.py)
            file_stem = file_path.replace("/", ".").removesuffix(".py").removesuffix(".ts").removesuffix(".js")
            importers = graph.conn.execute(
                """SELECT DISTINCT substr(source_qualified, 1, instr(source_qualified || '::', '::') - 1) as src_file
                   FROM edges
                   WHERE kind IN ('IMPORTS_FROM', 'CALLS', 'INHERITS')
                   AND (target_qualified LIKE ? OR target_qualified LIKE ?)
                """,
                (f"%{file_stem}%", f"%{file_path.split('/')[-1].split('.')[0]}%"),
            ).fetchall()
            for r in importers:
                src_file = r["src_file"]
                if src_file and src_file not in seen:
                    seen.add(src_file)
                    dependents.add(src_file)
                    next_queue.append(src_file)
        queue = next_queue
        depth += 1

    return list(dependents)[:max_files]


def incremental_update(
    repo_root: Path,
    graph: GraphStore,
    config: Config,
    since: str = "HEAD~1",
) -> dict:
    """Incremental update: re-parse changed files AND their dependents (CRG pattern).

    Returns stats dict: {changed_files, dependents, parsed, deleted, errors}
    """
    # Get changed files from git
    try:
        result = subprocess.run(
            ["git", "diff", "--name-only", since],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=10,
        )
        changed_files = [f for f in result.stdout.strip().split("\n") if f] if result.returncode == 0 else []
    except (subprocess.TimeoutExpired, FileNotFoundError):
        changed_files = []

    # Also get untracked files
    try:
        result = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
            timeout=10,
        )
        untracked = [f for f in result.stdout.strip().split("\n") if f] if result.returncode == 0 else []
        changed_files.extend(untracked)
    except (subprocess.TimeoutExpired, FileNotFoundError):
        pass

    # Find dependent files (files that import changed files)
    dependents = _find_dependents(graph, changed_files)
    all_files = list(set(changed_files + dependents))

    parsed = 0
    deleted = 0
    errors = 0

    for rel_path in all_files:
        if _should_ignore(rel_path, config.ignore_patterns):
            continue

        full_path = repo_root / rel_path

        if not full_path.exists():
            # File was deleted
            graph.delete_nodes_by_file(rel_path)
            graph.delete_file_meta(rel_path)
            deleted += 1
            continue

        lang = get_language_for_file(rel_path)
        if lang is None:
            continue

        # Check if actually changed
        current_hash = compute_file_hash(full_path)
        stored_hash = graph.get_file_hash(rel_path)
        if stored_hash == current_hash:
            continue

        try:
            parse_result = parse_file(full_path, repo_root)
            if parse_result:
                graph.delete_nodes_by_file(rel_path)
                _store_parse_result(graph, parse_result)
                parsed += 1
        except Exception as e:
            logger.warning("Error parsing %s: %s", rel_path, e)
            errors += 1

    graph.commit()

    return {
        "changed_files": len(changed_files),
        "dependents": len(dependents),
        "parsed": parsed,
        "deleted": deleted,
        "errors": errors,
    }


def watch(
    repo_root: Path,
    graph: GraphStore,
    config: Config,
    debounce_seconds: float = 2.0,
    callback: callable | None = None,
) -> None:
    """Watch for file changes and auto-update the graph. Blocks until interrupted.

    Uses watchdog for filesystem events with debouncing.
    """
    import time
    from watchdog.observers import Observer
    from watchdog.events import FileSystemEventHandler

    changed_files: set[str] = set()
    last_update = time.time()

    class GraphUpdateHandler(FileSystemEventHandler):
        def on_any_event(self, event):
            if event.is_directory:
                return
            src = event.src_path
            try:
                rel = str(Path(src).relative_to(repo_root))
            except ValueError:
                return
            if _should_ignore(rel, config.ignore_patterns):
                return
            lang = get_language_for_file(rel)
            if lang is None:
                return
            changed_files.add(rel)

    handler = GraphUpdateHandler()
    observer = Observer()
    observer.schedule(handler, str(repo_root), recursive=True)
    observer.start()

    logger.info("Watching %s for changes (debounce: %.1fs)...", repo_root, debounce_seconds)

    try:
        while True:
            time.sleep(0.5)
            now = time.time()
            if changed_files and (now - last_update) >= debounce_seconds:
                files_to_update = list(changed_files)
                changed_files.clear()
                last_update = now

                parsed = 0
                for rel_path in files_to_update:
                    full_path = repo_root / rel_path
                    if not full_path.exists():
                        graph.delete_nodes_by_file(rel_path)
                        graph.delete_file_meta(rel_path)
                        continue

                    current_hash = compute_file_hash(full_path)
                    stored_hash = graph.get_file_hash(rel_path)
                    if stored_hash == current_hash:
                        continue

                    try:
                        result = parse_file(full_path, repo_root)
                        if result:
                            graph.delete_nodes_by_file(rel_path)
                            _store_parse_result(graph, result)
                            parsed += 1
                    except Exception as e:
                        logger.warning("Watch update error for %s: %s", rel_path, e)

                if parsed > 0:
                    graph.commit()
                    logger.info("Auto-updated %d files", parsed)
                    if callback:
                        callback(parsed, files_to_update)

    except KeyboardInterrupt:
        observer.stop()
    observer.join()
