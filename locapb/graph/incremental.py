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


def _collect_source_files(
    repo_root: Path,
    config: Config,
) -> list[Path]:
    """Collect all parseable source files in the repo."""
    files: list[Path] = []
    max_size = config.max_file_size_kb * 1024

    for path in repo_root.rglob("*"):
        if not path.is_file():
            continue

        rel = str(path.relative_to(repo_root))
        if _should_ignore(rel, config.ignore_patterns):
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
        )

    for edge in result.edges:
        graph.upsert_edge(
            source_qualified=edge.source,
            target_qualified=edge.target,
            kind=edge.kind,
            line=edge.line,
        )

    graph.upsert_file_meta(
        file_path=result.file_path,
        hash=result.file_hash,
        language=result.language,
        node_count=len(result.nodes),
    )


def full_build(
    repo_root: Path,
    graph: GraphStore,
    config: Config,
    force: bool = False,
    progress_callback: callable | None = None,
) -> dict:
    """Full graph build. Skips unchanged files unless force=True.

    Returns stats dict: {total_files, parsed, skipped, errors, nodes, edges}
    """
    files = _collect_source_files(repo_root, config)
    total = len(files)
    parsed = 0
    skipped = 0
    errors = 0

    for i, file_path in enumerate(files):
        rel = str(file_path.relative_to(repo_root))

        if progress_callback:
            progress_callback(i + 1, total, rel)

        # Check if file changed (SHA-256 skip)
        if not force:
            current_hash = compute_file_hash(file_path)
            stored_hash = graph.get_file_hash(rel)
            if stored_hash == current_hash:
                skipped += 1
                continue

        try:
            result = parse_file(file_path, repo_root)
            if result:
                # Delete old nodes for this file before storing new ones
                graph.delete_nodes_by_file(rel)
                _store_parse_result(graph, result)
                parsed += 1
            else:
                skipped += 1
        except Exception as e:
            logger.warning("Error parsing %s: %s", rel, e)
            errors += 1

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


def incremental_update(
    repo_root: Path,
    graph: GraphStore,
    config: Config,
    since: str = "HEAD~1",
) -> dict:
    """Incremental update: only re-parse files changed since the given commit.

    Returns stats dict: {changed_files, parsed, deleted, errors}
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

    parsed = 0
    deleted = 0
    errors = 0

    for rel_path in changed_files:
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
