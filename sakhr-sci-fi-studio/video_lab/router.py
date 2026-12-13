"""Capability, VRAM, license, and quota-aware model router."""

from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import Modality, ModelEntry
from core.models_registry import ModelRegistry
from memory.repository import StudioRepository


class RoutingError(RuntimeError):
    """Raised when no model satisfies modality, license, VRAM, and quota constraints."""


class ModelRoutingRequest(BaseModel):
    """Constraints governing model selection for a studio pipeline step."""

    model_config = ConfigDict(extra="forbid")

    modality: Modality
    preferred_model_id: str | None = None
    commercial_required: bool = True
    available_vram_gb: float = Field(default=0.0, ge=0.0)
    allow_gpu_worker_offload: bool = False
    allow_disabled_workers: bool = False
    usage_date: str | None = None


class ModelRoutingDecision(BaseModel):
    """Selected model plus explicit audit trail of rejected candidates."""

    model_config = ConfigDict(extra="forbid")

    selected_model: ModelEntry
    used_fallback: bool = False
    rejected_reasons: dict[str, str] = Field(default_factory=dict)


class ModelRouter:
    """Routes requests across registered models enforcing license, VRAM, and quota rules."""

    def __init__(
        self,
        registry: ModelRegistry | None = None,
        repository: StudioRepository | None = None,
    ) -> None:
        self.registry = registry or ModelRegistry()
        self.repository = repository

    @staticmethod
    def _today_utc(override: str | None) -> str:
        return override or datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def _check_candidate(
        self,
        entry: ModelEntry,
        req: ModelRoutingRequest,
        usage_date: str,
    ) -> str | None:
        if entry.modality != req.modality:
            return f"Modality mismatch ({entry.modality.value} != {req.modality.value})"

        if req.commercial_required and not entry.commercial_allowed:
            return f"License '{entry.license}' blocked when commercial_required=True"

        if not req.allow_disabled_workers and not entry.enabled_in_milestone_2:
            return "Model is disabled in Milestone 2 local runtime"

        if entry.requires_gpu_worker and not req.allow_gpu_worker_offload:
            return "Requires external GPU worker offload (allow_gpu_worker_offload=False)"

        if entry.vram_required_gb > req.available_vram_gb and not req.allow_gpu_worker_offload:
            return (
                f"Requires {entry.vram_required_gb} GB VRAM > available {req.available_vram_gb} GB"
            )

        daily_limit = entry.quota.daily_request_limit
        if daily_limit is not None and self.repository is not None:
            used = self.repository.get_model_quota_usage(entry.model_id, usage_date)
            if used >= daily_limit:
                return f"Daily quota exhausted ({used}/{daily_limit} on {usage_date})"

        return None

    def route(
        self,
        req: ModelRoutingRequest,
        record_usage: bool = True,
    ) -> ModelRoutingDecision:
        """Select the best eligible model or fall back to an eligible CPU-safe model."""
        usage_date = self._today_utc(req.usage_date)
        rejected: dict[str, str] = {}
        used_fallback = False

        if req.preferred_model_id:
            preferred = self.registry.get(req.preferred_model_id)
            if preferred is None:
                rejected[req.preferred_model_id] = "Model not found in registry"
                used_fallback = True
            else:
                reason = self._check_candidate(preferred, req, usage_date)
                if reason is None:
                    if record_usage and self.repository is not None:
                        self.repository.increment_model_quota(preferred.model_id, usage_date)
                    return ModelRoutingDecision(
                        selected_model=preferred,
                        used_fallback=False,
                        rejected_reasons=rejected,
                    )
                rejected[preferred.model_id] = reason
                used_fallback = True

        candidates = self.registry.list_models(modality=req.modality)
        # Prefer local CPU-capable models first when available_vram_gb == 0
        candidates.sort(key=lambda m: (not m.local_capable, m.vram_required_gb, m.model_id))

        for entry in candidates:
            if entry.model_id in rejected:
                continue
            reason = self._check_candidate(entry, req, usage_date)
            if reason is None:
                if record_usage and self.repository is not None:
                    self.repository.increment_model_quota(entry.model_id, usage_date)
                return ModelRoutingDecision(
                    selected_model=entry,
                    used_fallback=used_fallback,
                    rejected_reasons=rejected,
                )
            rejected[entry.model_id] = reason

        raise RoutingError(
            f"No eligible model for modality={req.modality.value}. Rejections: {rejected}"
        )
