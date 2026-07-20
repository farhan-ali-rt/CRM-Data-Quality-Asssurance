from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from crm_health.domain import AuthConfig, ConnectionProfile, SamplingConfig


def project_root() -> Path:
    """Repo root: .../crm-health-assessment (parent of src/)."""
    return Path(__file__).resolve().parents[2]


def load_env(env_file: Path | None = None) -> None:
    root = project_root()
    path = env_file or (root / ".env")
    if path.exists():
        load_dotenv(path)
    else:
        load_dotenv()


def _parse_auth(raw: dict[str, Any]) -> AuthConfig:
    return AuthConfig(
        type=str(raw["type"]),
        login_url=str(raw.get("login_url", "https://login.salesforce.com")),
        client_id_env=str(raw["client_id_env"]),
        client_secret_env=str(raw["client_secret_env"]),
        refresh_token_env=raw.get("refresh_token_env"),
        username_env=raw.get("username_env"),
        private_key_path=raw.get("private_key_path"),
        audience=raw.get("audience"),
    )


def _parse_sampling(raw: dict[str, Any] | None) -> SamplingConfig:
    raw = raw or {}
    return SamplingConfig(
        max_records=int(raw.get("max_records", 10_000)),
        small_object_threshold=int(raw.get("small_object_threshold", 5_000)),
        pk_chunking_threshold=int(raw.get("pk_chunking_threshold", 500_000)),
        pk_chunk_size=int(raw.get("pk_chunk_size", 250_000)),
        max_concurrent_objects=int(raw.get("max_concurrent_objects", 3)),
        low_usage_field_threshold=float(raw.get("low_usage_field_threshold", 0.01)),
    )


def _parse_connection(raw: dict[str, Any]) -> ConnectionProfile:
    return ConnectionProfile(
        id=str(raw["id"]),
        crm_type=str(raw["crm_type"]),
        auth=_parse_auth(raw["auth"]),
        api_version=str(raw.get("api_version", "61.0")),
        objects=list(raw.get("objects") or []),
        sampling=_parse_sampling(raw.get("sampling")),
    )


def load_connections_file(path: Path | None = None) -> list[ConnectionProfile]:
    root = project_root()
    candidates = []
    if path:
        candidates.append(path)
    else:
        candidates.extend(
            [
                root / "configs" / "connections.yaml",
                root / "configs" / "connections.example.yaml",
            ]
        )
    for candidate in candidates:
        if candidate.exists():
            data = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
            return [_parse_connection(c) for c in data.get("connections", [])]
    raise FileNotFoundError(
        "No connections file found. Copy configs/connections.example.yaml "
        "to configs/connections.yaml and set secrets in .env."
    )


def get_connection(connection_id: str, path: Path | None = None) -> ConnectionProfile:
    connections = load_connections_file(path)
    for conn in connections:
        if conn.id == connection_id:
            return conn
    known = ", ".join(c.id for c in connections) or "(none)"
    raise KeyError(f"Connection '{connection_id}' not found. Known: {known}")


def require_env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise EnvironmentError(
            f"Environment variable '{name}' is required but not set. "
            "Copy .env.example to .env and fill in values."
        )
    return value


def playbooks_dir() -> Path:
    return project_root() / "playbooks"
