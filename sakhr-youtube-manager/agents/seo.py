"""SEOAgent: generates YouTube titles, descriptions, tags, and SceneDatabase-grounded chapters."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import ContentStrategyBrief


class ChapterMarker(BaseModel):
    """Single YouTube description chapter timestamp."""

    model_config = ConfigDict(extra="forbid")

    timestamp: str
    title: str


class SEOMetadataPackage(BaseModel):
    """Validated YouTube publishing metadata grounded in strategy and SceneDatabase."""

    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=3, max_length=100)
    description: str = Field(..., min_length=10, max_length=5000)
    tags: list[str] = Field(default_factory=list)
    chapters: list[ChapterMarker] = Field(default_factory=list)


def _format_mm_ss(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    mins, secs = divmod(total, 60)
    return f"{mins:02d}:{secs:02d}"


class SEOAgent:
    """Builds YouTube-compliant titles (<=100 chars), tags, descriptions, and chapters."""

    name = "SEOAgent"

    def generate(
        self,
        *,
        strategy: ContentStrategyBrief,
        scene_database: dict[str, Any] | None = None,
    ) -> SEOMetadataPackage:
        raw_title = strategy.working_title.strip()
        if scene_database and scene_database.get("manifest", {}).get("title"):
            manifest_title = str(scene_database["manifest"]["title"]).strip()
            if manifest_title:
                raw_title = manifest_title
        title = raw_title[:97].rstrip() + "..." if len(raw_title) > 100 else raw_title

        chapters: list[ChapterMarker] = []
        cursor = 0.0
        scenes = (scene_database or {}).get("scenes", [])
        if scenes:
            for scene in sorted(scenes, key=lambda s: s.get("scene_number", 0)):
                chapters.append(
                    ChapterMarker(
                        timestamp=_format_mm_ss(cursor),
                        title=str(scene.get("title", f"Scene {scene.get('scene_number', 1)}")),
                    )
                )
                cursor += float(scene.get("estimated_duration_seconds", 10.0))
        else:
            chapters.append(ChapterMarker(timestamp="00:00", title=title))

        logline = (
            str(scene_database["manifest"].get("logline", ""))
            if scene_database and "manifest" in scene_database
            else ""
        )
        chapter_lines = "\n".join(f"{c.timestamp} {c.title}" for c in chapters)
        desc_parts = [
            strategy.audience_hook.strip(),
            logline.strip() if logline else "",
            "Chapters:\n" + chapter_lines,
        ]
        description = "\n\n".join(part for part in desc_parts if part)[:5000]

        seen_tags: set[str] = set()
        normalized_tags: list[str] = []
        raw_tags = list(strategy.tags)
        if scene_database and scene_database.get("manifest", {}).get("themes"):
            raw_tags.extend(str(t) for t in scene_database["manifest"]["themes"])
        for tag in raw_tags:
            clean = tag.strip().lower()
            if clean and clean not in seen_tags:
                seen_tags.add(clean)
                normalized_tags.append(clean)

        return SEOMetadataPackage(
            title=title,
            description=description,
            tags=normalized_tags[:15],
            chapters=chapters,
        )
