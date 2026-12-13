"""Typed async and sync HTTP clients targeting sakhr-sci-fi-studio."""

from __future__ import annotations

from collections.abc import Callable
import hashlib
import logging
from typing import Any

import httpx

from core.contracts import (
    ApprovalDecision,
    ApprovalRequest,
    ApprovalStatus,
    ContentStrategyBrief,
    ProductionBundleRequest,
    ProductionBundleStatus,
    ProductionJobRequest,
    ProductionJobStatus,
)
from core.logging import get_logger, log_event
from production_client.exceptions import HumanApprovalRequiredError, StudioApiError


def derive_idempotency_key(strategy: ContentStrategyBrief, suffix: str = "") -> str:
    """Create a deterministic idempotency key for a strategy brief."""
    raw = f"{strategy.strategy_id}:{strategy.working_title}:{strategy.studio_prompt}:{suffix}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]
    prefix = f"ym-{suffix}-" if suffix else "ym-"
    return f"{prefix}{strategy.strategy_id}-{digest}"


def _enforce_strategy_approval(
    strategy: ContentStrategyBrief,
    approval: ApprovalRequest | None,
) -> None:
    if strategy.requires_human_approval:
        if approval is None or approval.status != ApprovalStatus.APPROVED:
            raise HumanApprovalRequiredError(
                "Strategy requires an APPROVED human ApprovalRequest before studio dispatch."
            )
        if not approval.reviewer or approval.reviewer in {"anonymous", "bot", "auto"}:
            raise HumanApprovalRequiredError(
                "Approval gate requires a valid human reviewer identity."
            )


def build_job_request_from_strategy(
    strategy: ContentStrategyBrief,
    approval: ApprovalRequest | None,
    idempotency_key: str | None = None,
    require_studio_approval: bool = True,
) -> ProductionJobRequest:
    """Enforce manager-side human approval gate and construct ProductionJobRequest."""
    _enforce_strategy_approval(strategy, approval)
    key = idempotency_key or derive_idempotency_key(strategy)
    pre_approved_by = (
        approval.reviewer
        if (approval is not None and approval.status == ApprovalStatus.APPROVED and not require_studio_approval)
        else None
    )
    return ProductionJobRequest(
        idempotency_key=key,
        project_title=strategy.working_title,
        prompt=strategy.studio_prompt,
        target_format=strategy.target_format,
        target_duration_seconds=strategy.target_duration_seconds,
        requested_by="sakhr-youtube-manager",
        require_human_approval=require_studio_approval,
        pre_approved_by=pre_approved_by,
        tags=strategy.tags,
        metadata={
            "strategy_id": strategy.strategy_id,
            "manager_approval_id": approval.approval_id if approval else None,
        },
    )


def build_bundle_request_from_strategy(
    strategy: ContentStrategyBrief,
    approval: ApprovalRequest | None,
    *,
    idempotency_key: str | None = None,
    require_studio_approval: bool = True,
    commercial_required: bool = True,
    available_vram_gb: float = 0.0,
) -> ProductionBundleRequest:
    """Enforce human approval gate and construct a Milestone 2 ProductionBundleRequest."""
    _enforce_strategy_approval(strategy, approval)
    key = idempotency_key or derive_idempotency_key(strategy, suffix="bundle")
    pre_approved_by = (
        approval.reviewer
        if (approval is not None and approval.status == ApprovalStatus.APPROVED and not require_studio_approval)
        else None
    )
    return ProductionBundleRequest(
        idempotency_key=key,
        project_title=strategy.working_title,
        prompt=strategy.studio_prompt,
        target_format=strategy.target_format,
        target_duration_seconds=strategy.target_duration_seconds,
        commercial_required=commercial_required,
        available_vram_gb=available_vram_gb,
        requested_by="sakhr-youtube-manager",
        require_human_approval=require_studio_approval,
        pre_approved_by=pre_approved_by,
        tags=strategy.tags,
        metadata={
            "strategy_id": strategy.strategy_id,
            "manager_approval_id": approval.approval_id if approval else None,
        },
    )


def _validate_approval_gate(require_human_approval: bool, pre_approved_by: str | None) -> None:
    if not require_human_approval and not pre_approved_by:
        raise HumanApprovalRequiredError(
            "Disabling studio human approval requires an explicit 'pre_approved_by' reviewer."
        )


def _parse_response(response: httpx.Response) -> dict[str, Any]:
    if response.status_code >= 400:
        detail: str
        try:
            body = response.json()
            detail = str(body.get("detail", body))
        except Exception:
            detail = response.text
        raise StudioApiError(status_code=response.status_code, detail=detail)
    return response.json()


class AsyncProductionClient:
    """Typed async HTTP client targeting sakhr-sci-fi-studio's job & bundle contracts."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8001",
        timeout: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
        logger: logging.Logger | None = None,
        token_provider: Callable[[], str | None] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._transport = transport
        self.logger = logger or get_logger("sakhr.youtube.production_client")
        self._token_provider = token_provider

    def _client(self) -> httpx.AsyncClient:
        headers: dict[str, str] = {}
        if self._token_provider is not None:
            tok = self._token_provider()
            if tok:
                headers["Authorization"] = f"Bearer {tok}"
        return httpx.AsyncClient(
            base_url=self.base_url,
            timeout=self.timeout,
            transport=self._transport,
            headers=headers or None,
        )

    async def health(self) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.get("/health")
            return _parse_response(resp)

    async def submit_job(self, request: ProductionJobRequest) -> ProductionJobStatus:
        """Submit a typed ProductionJobRequest with Idempotency-Key header."""
        _validate_approval_gate(request.require_human_approval, request.pre_approved_by)
        headers = {"Idempotency-Key": request.idempotency_key}
        async with self._client() as client:
            resp = await client.post(
                "/api/v1/jobs",
                json=request.model_dump(mode="json"),
                headers=headers,
            )
            data = _parse_response(resp)
        status = ProductionJobStatus.model_validate(data)
        log_event(
            self.logger,
            logging.INFO,
            "studio_job_submitted",
            job_id=status.job_id,
            idempotency_key=status.idempotency_key,
            state=status.state.value,
        )
        return status

    async def submit_strategy(
        self,
        strategy: ContentStrategyBrief,
        approval: ApprovalRequest | None,
        idempotency_key: str | None = None,
        require_studio_approval: bool = True,
    ) -> ProductionJobStatus:
        """Enforce human approval gate and submit a ContentStrategyBrief to the studio."""
        req = build_job_request_from_strategy(
            strategy=strategy,
            approval=approval,
            idempotency_key=idempotency_key,
            require_studio_approval=require_studio_approval,
        )
        return await self.submit_job(req)

    async def get_job_status(self, job_id: str) -> ProductionJobStatus:
        async with self._client() as client:
            resp = await client.get(f"/api/v1/jobs/{job_id}")
            return ProductionJobStatus.model_validate(_parse_response(resp))

    async def approve_job(self, job_id: str, decision: ApprovalDecision) -> ProductionJobStatus:
        async with self._client() as client:
            resp = await client.post(
                f"/api/v1/jobs/{job_id}/approve",
                json=decision.model_dump(mode="json"),
            )
            return ProductionJobStatus.model_validate(_parse_response(resp))

    async def get_scene_database(self, project_id: str) -> dict[str, Any]:
        async with self._client() as client:
            resp = await client.get(f"/api/v1/creative/projects/{project_id}/scene-db")
            return _parse_response(resp)

    async def submit_video_bundle(
        self,
        request: ProductionBundleRequest,
    ) -> ProductionBundleStatus:
        """Submit a Milestone 2 multi-scene video + SRT + thumbnail bundle request."""
        _validate_approval_gate(request.require_human_approval, request.pre_approved_by)
        headers = {"Idempotency-Key": request.idempotency_key}
        async with self._client() as client:
            resp = await client.post(
                "/api/v1/production/bundles",
                json=request.model_dump(mode="json"),
                headers=headers,
            )
            data = _parse_response(resp)
        status = ProductionBundleStatus.model_validate(data)
        log_event(
            self.logger,
            logging.INFO,
            "studio_bundle_submitted",
            bundle_job_id=status.bundle_job_id,
            idempotency_key=status.idempotency_key,
            state=status.state.value,
        )
        return status

    async def submit_strategy_bundle(
        self,
        strategy: ContentStrategyBrief,
        approval: ApprovalRequest | None,
        *,
        idempotency_key: str | None = None,
        require_studio_approval: bool = True,
        commercial_required: bool = True,
    ) -> ProductionBundleStatus:
        """Enforce human approval gate and request a Milestone 2 video bundle."""
        req = build_bundle_request_from_strategy(
            strategy=strategy,
            approval=approval,
            idempotency_key=idempotency_key,
            require_studio_approval=require_studio_approval,
            commercial_required=commercial_required,
        )
        return await self.submit_video_bundle(req)

    async def get_bundle_status(self, bundle_job_id: str) -> ProductionBundleStatus:
        async with self._client() as client:
            resp = await client.get(f"/api/v1/production/bundles/{bundle_job_id}")
            return ProductionBundleStatus.model_validate(_parse_response(resp))

    async def approve_bundle(
        self,
        bundle_job_id: str,
        decision: ApprovalDecision,
    ) -> ProductionBundleStatus:
        async with self._client() as client:
            resp = await client.post(
                f"/api/v1/production/bundles/{bundle_job_id}/approve",
                json=decision.model_dump(mode="json"),
            )
            return ProductionBundleStatus.model_validate(_parse_response(resp))


class ProductionClient:
    """Typed synchronous HTTP client targeting sakhr-sci-fi-studio's contracts."""

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:8001",
        timeout: float = 30.0,
        transport: httpx.BaseTransport | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._transport = transport
        self.logger = logger or get_logger("sakhr.youtube.production_client.sync")

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.base_url,
            timeout=self.timeout,
            transport=self._transport,
        )

    def health(self) -> dict[str, Any]:
        with self._client() as client:
            resp = client.get("/health")
            return _parse_response(resp)

    def submit_job(self, request: ProductionJobRequest) -> ProductionJobStatus:
        """Submit a typed ProductionJobRequest synchronously with idempotency key."""
        _validate_approval_gate(request.require_human_approval, request.pre_approved_by)
        headers = {"Idempotency-Key": request.idempotency_key}
        with self._client() as client:
            resp = client.post(
                "/api/v1/jobs",
                json=request.model_dump(mode="json"),
                headers=headers,
            )
            data = _parse_response(resp)
        status = ProductionJobStatus.model_validate(data)
        log_event(
            self.logger,
            logging.INFO,
            "studio_job_submitted_sync",
            job_id=status.job_id,
            idempotency_key=status.idempotency_key,
            state=status.state.value,
        )
        return status

    def submit_strategy(
        self,
        strategy: ContentStrategyBrief,
        approval: ApprovalRequest | None,
        idempotency_key: str | None = None,
        require_studio_approval: bool = True,
    ) -> ProductionJobStatus:
        """Enforce human approval gate and submit a strategy synchronously."""
        req = build_job_request_from_strategy(
            strategy=strategy,
            approval=approval,
            idempotency_key=idempotency_key,
            require_studio_approval=require_studio_approval,
        )
        return self.submit_job(req)

    def get_job_status(self, job_id: str) -> ProductionJobStatus:
        with self._client() as client:
            resp = client.get(f"/api/v1/jobs/{job_id}")
            return ProductionJobStatus.model_validate(_parse_response(resp))

    def approve_job(self, job_id: str, decision: ApprovalDecision) -> ProductionJobStatus:
        with self._client() as client:
            resp = client.post(
                f"/api/v1/jobs/{job_id}/approve",
                json=decision.model_dump(mode="json"),
            )
            return ProductionJobStatus.model_validate(_parse_response(resp))

    def get_scene_database(self, project_id: str) -> dict[str, Any]:
        with self._client() as client:
            resp = client.get(f"/api/v1/creative/projects/{project_id}/scene-db")
            return _parse_response(resp)

    def submit_video_bundle(
        self,
        request: ProductionBundleRequest,
    ) -> ProductionBundleStatus:
        """Submit a Milestone 2 video bundle request synchronously."""
        _validate_approval_gate(request.require_human_approval, request.pre_approved_by)
        headers = {"Idempotency-Key": request.idempotency_key}
        with self._client() as client:
            resp = client.post(
                "/api/v1/production/bundles",
                json=request.model_dump(mode="json"),
                headers=headers,
            )
            return ProductionBundleStatus.model_validate(_parse_response(resp))

    def get_bundle_status(self, bundle_job_id: str) -> ProductionBundleStatus:
        with self._client() as client:
            resp = client.get(f"/api/v1/production/bundles/{bundle_job_id}")
            return ProductionBundleStatus.model_validate(_parse_response(resp))

    def approve_bundle(
        self,
        bundle_job_id: str,
        decision: ApprovalDecision,
    ) -> ProductionBundleStatus:
        with self._client() as client:
            resp = client.post(
                f"/api/v1/production/bundles/{bundle_job_id}/approve",
                json=decision.model_dump(mode="json"),
            )
            return ProductionBundleStatus.model_validate(_parse_response(resp))
