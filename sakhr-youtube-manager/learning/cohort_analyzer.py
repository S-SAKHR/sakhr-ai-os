"""Evidence-based multi-week cohort analysis for PerformanceLearningAgent."""

from __future__ import annotations

from collections import defaultdict
from statistics import mean
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from core.contracts import AnalyticsSnapshot, StrategyRecommendation, TargetFormat


class CohortVideoRecord(BaseModel):
    """Joined publishing + analytics observation for cohort comparison."""

    model_config = ConfigDict(extra="forbid")

    youtube_video_id: str
    topic_niche: str
    target_format: TargetFormat
    hook_style: str
    duration_seconds: int = Field(..., ge=1)
    views: int = Field(..., ge=0)
    ctr: float | None = None
    average_view_duration_sec: float = Field(default=0.0, ge=0.0)
    watch_time_minutes: float = Field(default=0.0, ge=0.0)


class CohortMetricsSummary(BaseModel):
    """Empirical summary metrics for a single cohort bucket."""

    model_config = ConfigDict(extra="forbid")

    cohort_key: str
    sample_size: int
    avg_views: float
    avg_ctr: float | None
    avg_view_duration_sec: float
    views_delta_vs_baseline_pct: float


class PerformanceLearningAgent:
    """Analyzes multi-week publishing cohorts to derive empirical priority weights."""

    name = "PerformanceLearningAgent"

    def build_cohort_records(
        self,
        *,
        snapshots: list[AnalyticsSnapshot],
        video_metadata: dict[str, dict[str, Any]],
    ) -> list[CohortVideoRecord]:
        """Join non-competitor analytics snapshots with publishing/strategy metadata."""
        # Aggregate latest/max metrics per youtube_video_id
        latest_by_video: dict[str, AnalyticsSnapshot] = {}
        for snap in snapshots:
            if snap.is_external_competitor:
                continue
            prev = latest_by_video.get(snap.youtube_video_id)
            if prev is None or snap.snapshot_date >= prev.snapshot_date:
                latest_by_video[snap.youtube_video_id] = snap

        records: list[CohortVideoRecord] = []
        for vid, snap in latest_by_video.items():
            meta = video_metadata.get(vid, {})
            fmt_raw = meta.get("target_format", TargetFormat.SHORT_FILM.value)
            records.append(
                CohortVideoRecord(
                    youtube_video_id=vid,
                    topic_niche=str(meta.get("topic_niche", "hard-sci-fi-short-film")),
                    target_format=TargetFormat(fmt_raw),
                    hook_style=str(meta.get("hook_style", "telemetry_mystery")),
                    duration_seconds=int(meta.get("duration_seconds", 60)),
                    views=snap.views,
                    ctr=snap.ctr,
                    average_view_duration_sec=snap.average_view_duration_sec,
                    watch_time_minutes=snap.watch_time_minutes,
                )
            )
        return records

    @staticmethod
    def _summarize_group(
        groups: dict[str, list[CohortVideoRecord]],
        baseline_views: float,
    ) -> list[CohortMetricsSummary]:
        summaries: list[CohortMetricsSummary] = []
        for key, items in sorted(groups.items()):
            avg_v = mean(i.views for i in items)
            ctrs = [i.ctr for i in items if i.ctr is not None]
            avg_ctr = round(mean(ctrs), 2) if ctrs else None
            avg_dur = round(mean(i.average_view_duration_sec for i in items), 2)
            delta = ((avg_v - baseline_views) / baseline_views * 100.0) if baseline_views > 0 else 0.0
            summaries.append(
                CohortMetricsSummary(
                    cohort_key=key,
                    sample_size=len(items),
                    avg_views=round(avg_v, 2),
                    avg_ctr=avg_ctr,
                    avg_view_duration_sec=avg_dur,
                    views_delta_vs_baseline_pct=round(delta, 2),
                )
            )
        summaries.sort(key=lambda s: s.avg_views, reverse=True)
        return summaries

    @staticmethod
    def _duration_bucket(duration_seconds: int) -> str:
        if duration_seconds <= 45:
            return "short_15_45s"
        if duration_seconds <= 120:
            return "mid_46_120s"
        return "long_gt_120s"

    def analyze(
        self,
        *,
        channel_id: str,
        cycle_label: str,
        records: list[CohortVideoRecord],
    ) -> StrategyRecommendation:
        """Compute empirical cohort averages/deltas and output weighted StrategyRecommendation."""
        if not records:
            return StrategyRecommendation(
                channel_id=channel_id,
                cycle_label=cycle_label,
                findings={"sample_size": 0, "baseline_avg_views": 0.0},
                proposed_adjustments={
                    "topic_weights": {},
                    "preferred_format": TargetFormat.SHORT_FILM.value,
                    "recommended_duration_seconds": 60,
                    "hook_guidance": "No historical observations yet; maintain balanced exploration.",
                },
                confidence_note=(
                    "Sample size N=0; no empirical evidence available. Exploratory defaults retained."
                ),
            )

        baseline_views = mean(r.views for r in records)
        by_topic: dict[str, list[CohortVideoRecord]] = defaultdict(list)
        by_format: dict[str, list[CohortVideoRecord]] = defaultdict(list)
        by_hook: dict[str, list[CohortVideoRecord]] = defaultdict(list)
        by_duration: dict[str, list[CohortVideoRecord]] = defaultdict(list)

        for rec in records:
            by_topic[rec.topic_niche].append(rec)
            by_format[rec.target_format.value].append(rec)
            by_hook[rec.hook_style].append(rec)
            by_duration[self._duration_bucket(rec.duration_seconds)].append(rec)

        topic_summaries = self._summarize_group(by_topic, baseline_views)
        format_summaries = self._summarize_group(by_format, baseline_views)
        hook_summaries = self._summarize_group(by_hook, baseline_views)
        duration_summaries = self._summarize_group(by_duration, baseline_views)

        # Compute empirical normalized topic priority weights (clamped 0.5 .. 2.0)
        topic_weights: dict[str, float] = {}
        for ts in topic_summaries:
            ratio = (ts.avg_views / baseline_views) if baseline_views > 0 else 1.0
            topic_weights[ts.cohort_key] = round(max(0.5, min(2.0, ratio)), 3)

        best_format = format_summaries[0].cohort_key
        best_hook = hook_summaries[0].cohort_key
        best_dur_bucket = duration_summaries[0].cohort_key
        recommended_duration = {
            "short_15_45s": 30,
            "mid_46_120s": 75,
            "long_gt_120s": 180,
        }[best_dur_bucket]

        n = len(records)
        caveat = (
            "Low sample size (N<5); treat deltas as directional only, not predictive."
            if n < 5
            else f"Observed across N={n} videos; reflects historical channel averages with no guaranteed future or viral outcomes."
        )

        return StrategyRecommendation(
            channel_id=channel_id,
            cycle_label=cycle_label,
            findings={
                "sample_size": n,
                "baseline_avg_views": round(baseline_views, 2),
                "by_topic": [s.model_dump() for s in topic_summaries],
                "by_format": [s.model_dump() for s in format_summaries],
                "by_hook": [s.model_dump() for s in hook_summaries],
                "by_duration": [s.model_dump() for s in duration_summaries],
            },
            proposed_adjustments={
                "topic_weights": topic_weights,
                "preferred_format": best_format,
                "preferred_hook_style": best_hook,
                "recommended_duration_seconds": recommended_duration,
                "hook_guidance": (
                    f"Prioritize '{best_hook}' hook framing and '{topic_summaries[0].cohort_key}' "
                    f"topics based on +{topic_summaries[0].views_delta_vs_baseline_pct}% historical view delta."
                ),
            },
            confidence_note=caveat,
        )
