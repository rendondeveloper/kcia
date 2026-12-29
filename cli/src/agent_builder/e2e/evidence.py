"""Persist Maestro run artifacts under `.ai/local/e2e/`."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from agent_builder.e2e.fingerprint import compute_fingerprint


@dataclass
class FlowRunRecord:
    flow: str
    platform: str
    status: str  # passed | failed | flaky | skipped
    log_path: str | None = None
    screenshot_path: str | None = None
    hierarchy_path: str | None = None
    junit_path: str | None = None


@dataclass
class E2eEvidence:
    run_id: str
    fingerprint: str
    created_at: str
    records: list[FlowRunRecord] = field(default_factory=list)
    passed: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)
    flaky: list[str] = field(default_factory=list)
    not_run: list[str] = field(default_factory=list)


def evidence_root(repo_root: Path) -> Path:
    return repo_root / ".ai" / "local" / "e2e"


def latest_evidence_path(repo_root: Path) -> Path:
    return evidence_root(repo_root) / "latest.json"


def save_evidence(repo_root: Path, evidence: E2eEvidence) -> Path:
    root = evidence_root(repo_root)
    root.mkdir(parents=True, exist_ok=True)
    path = latest_evidence_path(repo_root)
    path.write_text(
        json.dumps(
            {
                **asdict(evidence),
                "records": [asdict(r) for r in evidence.records],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return path


def load_evidence(repo_root: Path) -> E2eEvidence | None:
    path = latest_evidence_path(repo_root)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    records = [FlowRunRecord(**item) for item in data.get("records", [])]
    return E2eEvidence(
        run_id=data["run_id"],
        fingerprint=data["fingerprint"],
        created_at=data["created_at"],
        records=records,
        passed=list(data.get("passed", [])),
        failed=list(data.get("failed", [])),
        flaky=list(data.get("flaky", [])),
        not_run=list(data.get("not_run", [])),
    )


def evidence_is_current(repo_root: Path) -> tuple[bool, str | None]:
    evidence = load_evidence(repo_root)
    if evidence is None:
        return False, "no Maestro E2E evidence recorded for this task"
    current = compute_fingerprint(repo_root)
    if current is None:
        return True, None
    if evidence.fingerprint != current:
        return False, "E2E evidence is stale (code or flows changed since the last run)"
    if evidence.failed or evidence.not_run:
        return False, "last E2E run had failures or incomplete flows"
    return True, None


def new_run_id() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")