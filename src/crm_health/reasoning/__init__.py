from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from crm_health.domain import AssessmentReport, Finding, ObjectProfile


@dataclass(frozen=True)
class ReasoningContext:
    """Input context for the optional reasoning layer (Phase B+)."""

    connection_id: str
    playbook_ids: list[str]
    profiles: list[ObjectProfile]
    findings: list[Finding]


@dataclass(frozen=True)
class ReasoningResult:
    """Output from a ReasoningProvider — findings may be enriched or re-prioritized."""

    findings: list[Finding]
    provider_id: str
    notes: str | None = None


class ReasoningProvider(ABC):
    """
    Pluggable reasoning layer on top of deterministic rule-engine findings.
    Mirrors AuthProvider: optional, swappable, never required for end-to-end runs.
    """

    @property
    @abstractmethod
    def provider_id(self) -> str:
        raise NotImplementedError

    @abstractmethod
    def reason(self, context: ReasoningContext) -> ReasoningResult:
        raise NotImplementedError


class NoOpReasoningProvider(ReasoningProvider):
    """Default provider — passes findings through unchanged (Phase A behavior)."""

    @property
    def provider_id(self) -> str:
        return "noop"

    def reason(self, context: ReasoningContext) -> ReasoningResult:
        return ReasoningResult(findings=list(context.findings), provider_id=self.provider_id)


def build_reasoning_provider(provider_id: str | None = None) -> ReasoningProvider:
    """
    Factory for ReasoningProvider implementations.
    Phase 3: only ``noop`` is implemented; Anthropic/OpenAI come in a later phase.
    """
    normalized = (provider_id or "noop").strip().lower()
    if normalized in {"noop", "none", "off", ""}:
        return NoOpReasoningProvider()
    raise ValueError(
        f"Unsupported reasoning provider '{provider_id}'. "
        "Supported: noop (default). Anthropic/OpenAI providers are planned for Phase B."
    )


def apply_reasoning(report: AssessmentReport, provider: ReasoningProvider | None = None) -> AssessmentReport:
    """Run the reasoning layer and return an updated report."""
    active = provider or NoOpReasoningProvider()
    ctx = ReasoningContext(
        connection_id=report.connection_id,
        playbook_ids=list(report.playbook_ids),
        profiles=list(report.profiles),
        findings=list(report.findings),
    )
    result = active.reason(ctx)
    return AssessmentReport(
        connection_id=report.connection_id,
        playbook_ids=report.playbook_ids,
        profiles=report.profiles,
        findings=result.findings,
        status=report.status,
        error_summary=report.error_summary,
        reasoning_provider=result.provider_id,
    )
