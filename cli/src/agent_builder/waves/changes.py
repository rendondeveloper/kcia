"""Discover files changed during the current work cycle."""

from __future__ import annotations

from pathlib import Path

import pathspec

from agent_builder.git.cycle import load_cycle
from agent_builder.git.repo import GitError, run_git
from agent_builder.profiles.schema import Manifest


def changed_files(repo_root: Path) -> list[Path]:
    """Paths changed vs the cycle base (or HEAD) plus uncommitted and untracked."""
    repo_root = repo_root.resolve()
    names: list[str] = []
    cycle = load_cycle(repo_root)
    try:
        if cycle and cycle.base_branch:
            merge_base = run_git(
                repo_root, "merge-base", "HEAD", cycle.base_branch
            ).strip()
            if merge_base:
                names.extend(
                    _lines(
                        run_git(repo_root, "diff", "--name-only", merge_base)
                    )
                )
        else:
            names.extend(_lines(run_git(repo_root, "diff", "--name-only", "HEAD")))
    except GitError:
        pass
    try:
        names.extend(_lines(run_git(repo_root, "diff", "--name-only")))
        names.extend(
            _lines(
                run_git(
                    repo_root,
                    "ls-files",
                    "--others",
                    "--exclude-standard",
                )
            )
        )
    except GitError:
        pass

    seen: set[str] = set()
    paths: list[Path] = []
    for name in names:
        if not name or name in seen:
            continue
        seen.add(name)
        path = repo_root / name
        if path.is_file():
            paths.append(path)
    return paths


def files_for_profile(
    paths: list[Path],
    repo_root: Path,
    roots: list[str],
) -> list[Path]:
    """Keep paths that fall under a profile manifest `roots` entry."""
    if not roots:
        return list(paths)
    specs = [pathspec.PathSpec.from_lines("gitwildmatch", roots)]
    result: list[Path] = []
    for path in paths:
        try:
            rel = path.resolve().relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            continue
        if any(spec.match_file(rel) for spec in specs):
            result.append(path)
    return result


def filter_test_files(
    paths: list[Path],
    repo_root: Path,
    roots: list[str],
    test_globs: list[str],
) -> list[Path]:
    """Changed paths that look like test files for this profile."""
    if not test_globs:
        return []
    spec = pathspec.PathSpec.from_lines("gitwildmatch", test_globs)
    scoped = files_for_profile(paths, repo_root, roots)
    result: list[Path] = []
    for path in scoped:
        try:
            rel = path.resolve().relative_to(repo_root.resolve()).as_posix()
        except ValueError:
            continue
        if spec.match_file(rel):
            result.append(path)
    return result


def declared_test_paths(
    repo_root: Path,
    manifest: Manifest,
    profile_id: str,
    declared: list[str],
) -> list[Path]:
    """Plan-declared test paths that exist on disk and belong to the profile."""
    entry = next((p for p in manifest.profiles if p.id == profile_id), None)
    roots = entry.roots if entry else ["."]
    existing: list[Path] = []
    for rel in declared:
        path = (repo_root / rel).resolve()
        if not path.is_file():
            continue
        if files_for_profile([path], repo_root, roots):
            existing.append(path)
    return existing


def _lines(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]
