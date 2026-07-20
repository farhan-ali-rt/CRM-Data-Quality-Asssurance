from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class AuthConfig:
    type: str
    login_url: str
    client_id_env: str
    client_secret_env: str
    refresh_token_env: str | None = None
    # JWT placeholders (Phase B)
    username_env: str | None = None
    private_key_path: str | None = None
    audience: str | None = None


@dataclass(frozen=True)
class SamplingConfig:
    max_records: int = 10_000
    small_object_threshold: int = 5_000
    pk_chunking_threshold: int = 500_000
    pk_chunk_size: int = 250_000
    max_concurrent_objects: int = 3
    low_usage_field_threshold: float = 0.01


@dataclass(frozen=True)
class ConnectionProfile:
    id: str
    crm_type: str
    auth: AuthConfig
    api_version: str = "61.0"
    objects: list[str] = field(default_factory=list)
    sampling: SamplingConfig = field(default_factory=SamplingConfig)


@dataclass
class FieldMeta:
    api_name: str
    label: str
    data_type: str
    length: int | None = None
    nillable: bool = True
    unique: bool = False
    external_id: bool = False
    custom: bool = False
    description: str | None = None
    inline_help_text: str | None = None
    reference_to: list[str] = field(default_factory=list)
    picklist_values: list[str] = field(default_factory=list)
    filterable: bool = True
    sortable: bool = True


@dataclass
class ObjectMeta:
    api_name: str
    label: str
    fields: list[FieldMeta] = field(default_factory=list)
    record_count_hint: int | None = None

    def field_map(self) -> dict[str, FieldMeta]:
        return {f.api_name: f for f in self.fields}


@dataclass
class FieldProfile:
    api_name: str
    null_count: int = 0
    blank_count: int = 0
    present_count: int = 0
    distinct_count: int = 0
    invalid_format_count: int = 0
    invalid_picklist_count: int = 0
    top_values: dict[str, int] = field(default_factory=dict)


@dataclass
class ObjectProfile:
    object_api_name: str
    sample_size: int
    strategy: str
    fields: dict[str, FieldProfile] = field(default_factory=dict)
    duplicate_groups: dict[str, int] = field(default_factory=dict)
    stale_count: int = 0
    orphan_lookup_counts: dict[str, int] = field(default_factory=dict)
    extras: dict[str, Any] = field(default_factory=dict)


@dataclass
class Finding:
    rule_id: str
    category: str
    dimension: str | None
    severity: str
    object_api_name: str | None
    message: str
    expected: str
    recommendation: str
    evidence: dict[str, Any] = field(default_factory=dict)
    weight: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "rule_id": self.rule_id,
            "category": self.category,
            "dimension": self.dimension,
            "severity": self.severity,
            "object_api_name": self.object_api_name,
            "message": self.message,
            "expected": self.expected,
            "recommendation": self.recommendation,
            "evidence": self.evidence,
            "weight": self.weight,
        }


@dataclass
class AssessmentReport:
    connection_id: str
    playbook_ids: list[str]
    profiles: list[ObjectProfile]
    findings: list[Finding]
    status: str = "complete"
    error_summary: str | None = None
    reasoning_provider: str | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "connection_id": self.connection_id,
            "playbook_ids": self.playbook_ids,
            "status": self.status,
            "error_summary": self.error_summary,
            "finding_count": len(self.findings),
            "findings": [f.to_dict() for f in self.findings],
            "profiles": [
                {
                    "object_api_name": p.object_api_name,
                    "sample_size": p.sample_size,
                    "strategy": p.strategy,
                    "stale_count": p.stale_count,
                    "duplicate_groups": p.duplicate_groups,
                    "orphan_lookup_counts": p.orphan_lookup_counts,
                    "fields": {
                        name: {
                            "null_count": fp.null_count,
                            "blank_count": fp.blank_count,
                            "present_count": fp.present_count,
                            "distinct_count": fp.distinct_count,
                            "invalid_format_count": fp.invalid_format_count,
                            "invalid_picklist_count": fp.invalid_picklist_count,
                        }
                        for name, fp in p.fields.items()
                    },
                }
                for p in self.profiles
            ],
        }
        if self.reasoning_provider is not None:
            payload["reasoning_provider"] = self.reasoning_provider
        return payload
