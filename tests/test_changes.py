"""Changed-file discovery for scoped validation."""

from __future__ import annotations

import subprocess
from pathlib import Path

from agent_builder.waves.changes import changed_files, filter_test_files


def _init_repo(repo: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "config", "user.email", "t@t.com"], cwd=repo, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=repo, check=True)
    (repo / "readme.md").write_text("hi\n", encoding="utf-8")
    subprocess.run(["git", "add", "readme.md"], cwd=repo, check=True)
    subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True)


def test_changed_files_includes_untracked_test(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    _init_repo(repo)
    test_path = repo / "test" / "foo_test.dart"
    test_path.parent.mkdir(parents=True)
    test_path.write_text("// test\n", encoding="utf-8")
    paths = changed_files(repo)
    assert test_path.resolve() in [p.resolve() for p in paths]


def test_test_files_for_profile_filters_globs(tmp_path: Path) -> None:
    repo = tmp_path / "r"
    repo.mkdir()
    _init_repo(repo)
    test_path = repo / "test" / "foo_test.dart"
    test_path.parent.mkdir(parents=True)
    test_path.write_text("// test\n", encoding="utf-8")
    lib = repo / "lib" / "a.dart"
    lib.parent.mkdir(parents=True)
    lib.write_text("// lib\n", encoding="utf-8")
    all_changed = changed_files(repo)
    tests = filter_test_files(
        all_changed,
        repo,
        ["**"],
        ["test/**/*_test.dart"],
    )
    assert test_path.resolve() in [p.resolve() for p in tests]
    assert lib.resolve() not in [p.resolve() for p in tests]
