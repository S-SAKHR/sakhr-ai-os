"""Base agent contract for sakhr-youtube-manager."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from core.llm import LLMProvider

InputT = TypeVar("InputT")
OutputT = TypeVar("OutputT")


class ManagerAgent(ABC, Generic[InputT, OutputT]):
    """Base contract for YouTube intelligence and strategy agents."""

    name: str = "ManagerAgent"

    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    @abstractmethod
    async def run(self, payload: InputT, **kwargs: Any) -> OutputT:
        """Execute the agent's task."""
