"""Base agent abstraction for sakhr-sci-fi-studio."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from core.llm import LLMProvider

InputT = TypeVar("InputT")
OutputT = TypeVar("OutputT")


class StudioAgent(ABC, Generic[InputT, OutputT]):
    """Base contract for modular studio creative agents."""

    name: str = "StudioAgent"

    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    @abstractmethod
    async def run(self, payload: InputT, **kwargs: Any) -> OutputT:
        """Execute the agent's single-responsibility creative task."""
