"""Discover Maestro flows and resolve subflow dependencies."""

from __future__ import annotations

import re
from pathlib import Path

_RUN_FLOW_RE = re.compile(
    r"runFlow:\s*(?:\{\s*file:\s*[\"']?([^\"'\s}]+)[\"']?\s*\}|([^\s#]+))",
    re.IGNORECASE,
)
_SUBFLOW_MARKERS = ("# subflow", "---\n# subflow", "tags:\n  - subflow")


def is_subflow_path(path: Path) -> bool:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    head = text[:400].lower()
    if "subflow" in path.name.lower():
        return True
    return any(marker in head for marker in _SUBFLOW_MARKERS)


def list_flow_files(maestro_dir: Path) -> list[Path]:
    if not maestro_dir.is_dir():
        return []
    files = sorted(maestro_dir.rglob("*.yaml")) + sorted(maestro_dir.rglob("*.yml"))
    unique: dict[str, Path] = {}
    for path in files:
        unique[str(path.resolve())] = path
    return [unique[k] for k in sorted(unique)]


def list_runnable_flows(maestro_dir: Path) -> list[Path]:
    return [p for p in list_flow_files(maestro_dir) if not is_subflow_path(p)]


def ordered_flows(maestro_dir: Path, order_file: Path | None) -> list[Path]:
    runnable = {p.resolve(): p for p in list_runnable_flows(maestro_dir)}
    if order_file and order_file.is_file():
        ordered: list[Path] = []
        for line in order_file.read_text(encoding="utf-8").splitlines():
            name = line.strip()
            if not name or name.startswith("#"):
                continue
            candidate = (maestro_dir / name).resolve()
            if candidate in runnable:
                ordered.append(runnable.pop(candidate))
        ordered.extend(sorted(runnable.values(), key=lambda p: p.name))
        return ordered
    return sorted(runnable.values(), key=lambda p: p.as_posix())


def runflow_dependencies(flow_path: Path, maestro_dir: Path) -> set[Path]:
    try:
        text = flow_path.read_text(encoding="utf-8")
    except OSError:
        return set()
    deps: set[Path] = set()
    for match in _RUN_FLOW_RE.finditer(text):
        ref = (match.group(1) or match.group(2) or "").strip()
        if not ref:
            continue
        target = (flow_path.parent / ref).resolve()
        if not target.is_file():
            target = (maestro_dir / ref).resolve()
        if target.is_file():
            deps.add(target)
    return deps


def dependents_of(maestro_dir: Path, changed: Path) -> list[Path]:
    """Flows that reference `changed` via runFlow (directly only)."""
    changed = changed.resolve()
    hits: list[Path] = []
    for flow in list_runnable_flows(maestro_dir):
        if flow.resolve() == changed:
            continue
        if changed in runflow_dependencies(flow, maestro_dir):
            hits.append(flow)
    return sorted(hits, key=lambda p: p.name)


def collect_subflow_dependents(
    maestro_dir: Path,
    subflow: Path,
    *,
    limit: int,
    prefer: list[Path],
) -> tuple[list[Path], list[Path]]:
    """Return up to `limit` runnable flows, plan flows first, then dependents."""
    subflow = subflow.resolve()
    dependents = dependents_of(maestro_dir, subflow)
    prefer_set = {p.resolve() for p in prefer}
    selected: list[Path] = []
    for p in prefer:
        if p.resolve() in {d.resolve() for d in dependents} or p.resolve() == subflow:
            if p not in selected:
                selected.append(p)
    for flow in dependents:
        if len(selected) >= limit:
            break
        if flow.resolve() not in prefer_set and flow not in selected:
            selected.append(flow)
    skipped = [f for f in dependents if f not in selected]
    return selected[:limit], skipped