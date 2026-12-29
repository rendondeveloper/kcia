"""Load and validate committed `.ai/e2e.yaml` project settings."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator

SUPPORTED_E2E_SCHEMA = 1
PlatformId = Literal["android", "ios"]

_FORBIDDEN_ENV_NAMES = frozenset({"production", "prod"})


class PlatformConfig(BaseModel):
    app_id: str
    build_command: str
    artifact_path: str
    device: str | None = None
    env_file: str | None = None
    environment_name: str
    flow_timeout_seconds: int = Field(default=300, ge=30, le=3600)

    @field_validator("environment_name")
    @classmethod
    def environment_not_production(cls, value: str) -> str:
        name = value.strip()
        if not name:
            raise ValueError("environment_name is required")
        if name.lower() in _FORBIDDEN_ENV_NAMES:
            raise ValueError("environment_name must not be production")
        return name


class AppConfig(BaseModel):
    id: str
    maestro_dir: str = ".maestro"
    cwd: str | None = None
    platforms: dict[PlatformId, PlatformConfig]

    @model_validator(mode="after")
    def has_at_least_one_platform(self) -> AppConfig:
        if not self.platforms:
            raise ValueError("apps[].platforms must include android and/or ios")
        return self


class SuiteOrder(BaseModel):
    file: str | None = None


class E2eProjectConfig(BaseModel):
    schema_version: int = SUPPORTED_E2E_SCHEMA
    enabled: bool = True
    apps: list[AppConfig] = Field(min_length=1)
    suite_order: SuiteOrder | None = None
    subflow_dependent_limit: int = Field(default=5, ge=1, le=50)

    @field_validator("schema_version")
    @classmethod
    def schema_ok(cls, value: int) -> int:
        if value != SUPPORTED_E2E_SCHEMA:
            raise ValueError(f"unsupported e2e schema_version {value}")
        return value


class E2eConfigError(ValueError):
    """`.ai/e2e.yaml` is missing or invalid."""


def e2e_config_path(repo_root: Path) -> Path:
    return repo_root / ".ai" / "e2e.yaml"


def load_e2e_config(repo_root: Path) -> E2eProjectConfig | None:
    path = e2e_config_path(repo_root)
    if not path.is_file():
        return None
    try:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        raise E2eConfigError(f"invalid YAML in {path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise E2eConfigError(f"{path} must be a mapping")
    if raw.get("enabled") is False:
        return None
    try:
        return E2eProjectConfig.model_validate(raw)
    except Exception as exc:
        raise E2eConfigError(str(exc)) from exc


def default_e2e_yaml(app_folder: str = ".") -> str:
    """Draft config using Flutter debug simulator defaults from common practice."""
    return f"""schema_version: 1
enabled: true
apps:
  - id: app
    maestro_dir: .maestro
    cwd: {app_folder}
    platforms:
      android:
        app_id: com.example.app
        build_command: flutter build apk --debug
        artifact_path: build/app/outputs/flutter-apk/app-debug.apk
        device: null
        env_file: .maestro/.env
        environment_name: staging
        flow_timeout_seconds: 300
      ios:
        app_id: com.example.app
        build_command: flutter build ios --simulator --debug
        artifact_path: build/ios/iphonesimulator/Runner.app
        device: null
        env_file: .maestro/.env
        environment_name: staging
        flow_timeout_seconds: 300
suite_order:
  file: null
subflow_dependent_limit: 5
"""


def write_e2e_init(repo_root: Path, *, app_cwd: str = ".") -> Path:
    path = e2e_config_path(repo_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file():
        return path
    path.write_text(default_e2e_yaml(app_cwd), encoding="utf-8")
    return path