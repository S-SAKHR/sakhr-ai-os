"""Video Lab package: model registry, router, GPU worker packets, and long-form engine."""

from video_lab.contracts import VideoLabCapability
from video_lab.longform_engine import (
    LongformCheckpoint,
    LongformVideoEngine,
    PlannedShot,
    ShotExecutionPlan,
    ShotExecutionStrategy,
)
from video_lab.model_registry import (
    HardwareRequirementError,
    LicensePolicyError,
    ModelRegistry,
)
from video_lab.router import (
    ModelRouter,
    ModelRoutingDecision,
    ModelRoutingRequest,
    RoutingError,
)
from video_lab.worker_packet import (
    GPUWorkerPacket,
    GPUWorkerResultPacket,
    WorkerClipArtifact,
    WorkerPacketIntegrityError,
    WorkerShotTask,
    export_worker_packet,
    export_worker_result,
    import_worker_result,
    load_worker_packet,
)

__all__ = [
    "GPUWorkerPacket",
    "GPUWorkerResultPacket",
    "HardwareRequirementError",
    "LicensePolicyError",
    "LongformCheckpoint",
    "LongformVideoEngine",
    "ModelRegistry",
    "ModelRouter",
    "ModelRoutingDecision",
    "ModelRoutingRequest",
    "PlannedShot",
    "RoutingError",
    "ShotExecutionPlan",
    "ShotExecutionStrategy",
    "VideoLabCapability",
    "WorkerClipArtifact",
    "WorkerPacketIntegrityError",
    "WorkerShotTask",
    "export_worker_packet",
    "export_worker_result",
    "import_worker_result",
    "load_worker_packet",
]
