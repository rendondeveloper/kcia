"""Code fingerprint for E2E evidence staleness checks."""

from __future__ import annotations

import hashlib
from pathlib import Path

from agent_builder.e2e.config import E2eProjectConfig, load_e2e_config

_FINGERPRINT_SUFFIXES = frozenset(
    {".dart", ".yaml", ".yml", ".gradle", ".kt", ".swift", ".plist", ".xml"}
)


def _iter_fingerprint_paths(repo_root: Path, config: E2eProjectConfig) -> list[Path]:
    paths: list[Path] = []
    e2e_path = repo_root / ".ai" / "e2e.yaml"
    if e2e_path.is_file():
        paths.append(e2e_path)
    for app in config.apps:
        base = repo_root / (app.cwd or ".")
        maestro = base / app.maestro_dir
        if maestro.is_dir():
            paths.extend(sorted(maestro.rglob("*")))
        for folder in ("lib", "android", "ios"):
            root = base / folder
            if root.is_dir():
                for path in root.rglob("*"):
                    if path.is_file() and path.suffix.lower() in _FINGERPRINT_SUFFIXES:
                        paths.append(path)
    return [p for p in paths if p.is_file()]


def compute_fingerprint(repo_root: Path) -> str | None:
    config = load_e2e_config(repo_root)
    if config is None:
        return None
    digest = hashlib.sha256()
    for path in _iter_fingerprint_paths(repo_root, config):
        rel = path.relative_to(repo_root).as_posix().encode("utf-8")
        digest.update(rel)
        digest.update(path.read_bytes())
    return digest.hexdigest()