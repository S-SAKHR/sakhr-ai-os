"""TrendHunterAgent: surfaces sci-fi YouTube demand signals without scraping abuse."""

from __future__ import annotations

from typing import Any

from agents.base import ManagerAgent
from core.contracts import TrendReport


class TrendHunterAgent(ManagerAgent[str, TrendReport]):
    """Analyzes a seed sci-fi domain and emits structured TrendSignal candidates."""

    name = "TrendHunterAgent"

    async def run(self, payload: str, **kwargs: Any) -> TrendReport:
        system_prompt = (
            "You are TrendHunterAgent for a sci-fi YouTube studio. Identify high-signal, "
            "low-saturation sci-fi narrative niches and concise viewer hook angles."
        )
        return await self.llm.generate_structured(
            system_prompt=system_prompt,
            user_prompt=payload,
            response_model=TrendReport,
            context=kwargs,
        )
