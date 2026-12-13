"""ResearchAgent: synthesizes scientific anchors and visual references from a prompt."""

from __future__ import annotations

from typing import Any

from agents.base import StudioAgent
from core.contracts import ResearchDossier


class ResearchAgent(StudioAgent[str, ResearchDossier]):
    """Transforms a raw sci-fi prompt into grounded worldbuilding research notes."""

    name = "ResearchAgent"

    async def run(self, payload: str, **kwargs: Any) -> ResearchDossier:
        system_prompt = (
            "You are ResearchAgent in SAKHR Sci-Fi Studio. Produce grounded scientific anchors, "
            "visual references, and narrative risk notes for the sci-fi concept."
        )
        return await self.llm.generate_structured(
            system_prompt=system_prompt,
            user_prompt=payload,
            response_model=ResearchDossier,
            context=kwargs,
        )
