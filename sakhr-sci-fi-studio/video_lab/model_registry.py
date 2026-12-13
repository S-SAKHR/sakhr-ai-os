"""Video Lab model registry facade built directly on core.models_registry."""

from core.models_registry import (
    HardwareRequirementError,
    LicensePolicyError,
    ModelRegistry,
)

__all__ = [
    "HardwareRequirementError",
    "LicensePolicyError",
    "ModelRegistry",
]
