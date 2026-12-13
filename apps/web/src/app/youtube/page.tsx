"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  BarChart3,
  BrainCircuit,
  CheckCircle2,
  Plus,
  Rocket,
  Sparkles,
  TrendingUp,
  Youtube,
} from "lucide-react";
import { sakhrApi } from "@/lib/api";
import type { SystemCapabilitiesResponse, YouTubeConsoleOverview } from "@/lib/types";
import { CapabilityBadge } from "@/components/CapabilityBadge";
import { useSakhrTheme } from "@/components/ThemeProvider";

export default function YouTubeCommandCenterPage() {
  const { pushToast } = useSakhrTheme();
  const [overview, setOverview] = useState<YouTubeConsoleOverview | null>(null);
  const [caps, setCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [selectedChannelId, setSelectedChannelId] = useState<string>("");
  const [chTitle, setChTitle] = useState("");
  const [chHandle, setChHandle] = useState("");
  const [seedDomain, setSeedDomain] = useState("hard sci-fi orbital telemetry");
  const [ingestVideoId, setIngestVideoId] = useState("vid_sandbox_01");
  const [busy, setBusy] = useState(false);

  const loadOverview = useCallback(
    async (cid?: string) => {
      try {
        const [ov, cp] = await Promise.all([
          sakhrApi.getYoutubeOverview(cid || undefined),
          sakhrApi.getYoutubeCapabilities(),
        ]);
        setOverview(ov);
        setCaps(cp);
        if (ov.active_channel) setSelectedChannelId(ov.active_channel.channel_id);
      } catch (err) {
        pushToast({
          kind: "error",
          title: "YouTube Manager Unavailable",
          detail: err instanceof Error ? err.message : "Failed to load",
        });
      }
    },
    [pushToast],
  );

  useEffect(() => {
    loadOverview();
  }, [loadOverview]);

  const handleConnectChannel = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await sakhrApi.connectSandboxChannel(chTitle, chHandle);
      setChTitle("");
      setChHandle("");
      pushToast({ kind: "success", title: "Sandbox Channel Connected" });
      await loadOverview();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Channel Connect Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleGenerateStrategy = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      await sakhrApi.generateYoutubeStrategy({
        seed_domain: seedDomain,
        target_format: "short_film",
        target_duration_seconds: 24,
      });
      pushToast({ kind: "success", title: "Trend & Strategy Brief Generated" });
      await loadOverview(selectedChannelId);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Strategy Generation Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleProduceAndStage = async (strategyId: string) => {
    if (!overview?.active_channel) {
      pushToast({ kind: "warning", title: "Connect a channel first" });
      return;
    }
    setBusy(true);
    try {
      await sakhrApi.produceAndStageForChannel(overview.active_channel.channel_id, {
        strategy_id: strategyId,
        desired_privacy: "private",
        reviewer: "channel_operator",
      });
      pushToast({
        kind: "success",
        title: "Studio Bundle Produced & Staged",
        detail: "Queued in YouTube approval gate.",
      });
      await loadOverview(overview.active_channel.channel_id);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Produce & Stage Failed",
        detail: err instanceof Error ? err.message : "Ensure Studio API is running on port 8001",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleApprovePublish = async (recordId: string) => {
    if (!overview?.active_channel) return;
    setBusy(true);
    try {
      await sakhrApi.approveAndExecuteYoutubePublish(
        overview.active_channel.channel_id,
        recordId,
        "channel_operator",
      );
      pushToast({ kind: "success", title: "Sandbox Upload Executed" });
      await loadOverview(overview.active_channel.channel_id);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Publish Gate Error",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleIngestAnalytics = async () => {
    if (!overview?.active_channel) return;
    setBusy(true);
    try {
      await sakhrApi.ingestYoutubeAnalytics(overview.active_channel.channel_id, ingestVideoId);
      pushToast({ kind: "success", title: "Analytics Snapshot Ingested" });
      await loadOverview(overview.active_channel.channel_id);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Analytics Ingest Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleRunLearning = async () => {
    if (!overview?.active_channel) return;
    setBusy(true);
    try {
      await sakhrApi.analyzeChannelLearning(overview.active_channel.channel_id);
      pushToast({ kind: "success", title: "Cohort Learning Analysis Complete" });
      await loadOverview(overview.active_channel.channel_id);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Cohort Analysis Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setBusy(false);
    }
  };

  const liveYtStatus =
    caps?.capabilities.find((c) => c.id === "youtube_live_publish")?.status ??
    "CREDENTIALS_REQUIRED";

  const snapshots = overview?.analytics_snapshots ?? [];
  const maxViews = Math.max(100, ...snapshots.map((s) => s.views));

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <Youtube className="h-6 w-6 text-violet-400" /> YouTube Command Center
          </h1>
          <p className="text-sm text-slate-400">
            Channel-isolated strategy intelligence, approval-gated publishing, and cohort retention learning.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <div className="flex items-center gap-1.5 text-xs text-slate-400">
            <span>Live Publish:</span>
            <CapabilityBadge status={liveYtStatus} compact />
          </div>
          {overview && overview.channels.length > 0 && (
            <select
              value={selectedChannelId}
              onChange={(e) => {
                setSelectedChannelId(e.target.value);
                loadOverview(e.target.value);
              }}
              className="rounded-xl border border-violet-500/40 bg-surface px-3 py-2 text-xs text-white"
            >
              {overview.channels.map((ch) => (
                <option key={ch.channel_id} value={ch.channel_id}>
                  {ch.title} ({ch.handle})
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {/* Top Row: Connect Sandbox Channel + Trend Lab + Performance Chart */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <form onSubmit={handleConnectChannel} className="sakhr-panel space-y-3 p-4">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-cyan-300">
            <Plus className="h-4 w-4" /> Connect Sandbox Channel
          </h2>
          <input
            value={chTitle}
            onChange={(e) => setChTitle(e.target.value)}
            placeholder="Channel Title (e.g. Nexus Sci-Fi)"
            required
            className="w-full rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
          />
          <input
            value={chHandle}
            onChange={(e) => setChHandle(e.target.value)}
            placeholder="Handle (e.g. @nexus_scifi)"
            required
            className="w-full rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
          />
          <button
            disabled={busy}
            className="w-full rounded-xl bg-violet-600/30 py-2 text-xs font-semibold text-violet-100 hover:bg-violet-600/45"
          >
            Run Sandbox OAuth Connect
          </button>
        </form>

        <form onSubmit={handleGenerateStrategy} className="sakhr-panel space-y-3 p-4">
          <h2 className="flex items-center gap-2 text-sm font-semibold text-violet-300">
            <TrendingUp className="h-4 w-4" /> Trend & Strategy Generator
          </h2>
          <input
            value={seedDomain}
            onChange={(e) => setSeedDomain(e.target.value)}
            placeholder="Topic / Niche Seed"
            required
            minLength={3}
            className="w-full rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
          />
          <button
            disabled={busy}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-cyan-500/25 py-2 text-xs font-semibold text-cyan-100 hover:bg-cyan-500/35"
          >
            <Sparkles className="h-3.5 w-3.5" /> Generate Trend & Brief
          </button>
          <div className="text-[11px] text-slate-400">
            {overview?.quotas.map((q) => (
              <span key={q.bucket_name} className="mr-3 font-mono">
                {q.bucket_name}: {q.units_used}/{q.daily_limit}
              </span>
            ))}
          </div>
        </form>

        {/* Cyan / Violet Performance Chart + Cohort Learning Controls */}
        <div className="sakhr-panel sakhr-glow-violet flex flex-col justify-between p-4">
          <div>
            <div className="mb-2 flex items-center justify-between">
              <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
                <BarChart3 className="h-4 w-4 text-cyan-400" /> Analytics & Cohort Learning
              </h2>
              <span className="font-mono text-[10px] text-slate-400">
                {snapshots.length} snapshots
              </span>
            </div>
            {snapshots.length === 0 ? (
              <div className="flex h-20 items-center justify-center text-xs text-slate-500">
                Ingest analytics snapshots to render telemetry.
              </div>
            ) : (
              <div className="flex h-20 items-end gap-2 pt-2">
                {snapshots.slice(0, 10).map((s) => (
                  <div key={s.id} className="flex flex-1 flex-col items-center gap-1">
                    <div
                      style={{ height: `${Math.max(14, (s.views / maxViews) * 100)}%` }}
                      className="w-full rounded-t-md bg-gradient-to-t from-violet-600 to-cyan-400"
                      title={`${s.youtube_video_id}: ${s.views} views`}
                    />
                    <span className="truncate font-mono text-[9px] text-slate-400">
                      {s.views}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-800 pt-2.5">
            <input
              value={ingestVideoId}
              onChange={(e) => setIngestVideoId(e.target.value)}
              placeholder="Video ID"
              className="w-28 rounded-lg border border-slate-700 bg-canvas px-2 py-1 font-mono text-[11px] text-white"
            />
            <button
              type="button"
              disabled={busy || !overview?.active_channel}
              onClick={handleIngestAnalytics}
              className="rounded-lg border border-cyan-500/40 bg-cyan-500/15 px-2.5 py-1 text-[11px] text-cyan-200 disabled:opacity-40"
            >
              Ingest
            </button>
            <button
              type="button"
              disabled={busy || !overview?.active_channel}
              onClick={handleRunLearning}
              className="ml-auto inline-flex items-center gap-1 rounded-lg bg-violet-500/25 px-2.5 py-1 text-[11px] font-medium text-violet-200 disabled:opacity-40"
            >
              <BrainCircuit className="h-3 w-3" /> Cohort Learn
            </button>
          </div>
        </div>
      </div>

      {/* Strategy Briefs + Pending Publish Approvals & Learning Insights */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="sakhr-panel space-y-3 p-5">
          <h2 className="text-base font-semibold text-white">Strategy Briefs</h2>
          {(overview?.strategies ?? []).length === 0 ? (
            <div className="text-xs text-slate-400">Generate a strategy brief above.</div>
          ) : (
            <div className="space-y-3">
              {overview?.strategies.slice(0, 6).map((st) => (
                <div key={st.strategy_id} className="sakhr-elevated p-3.5">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <div className="text-sm font-semibold text-white">{st.working_title}</div>
                      <div className="mt-1 text-xs text-slate-400">{st.audience_hook}</div>
                    </div>
                    <button
                      disabled={busy || !overview?.active_channel}
                      onClick={() => handleProduceAndStage(st.strategy_id)}
                      className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-violet-500/25 px-2.5 py-1.5 text-xs font-medium text-violet-200 hover:bg-violet-500/40 disabled:opacity-40"
                    >
                      <Rocket className="h-3.5 w-3.5" /> Produce & Stage
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="sakhr-panel space-y-4 p-5">
          <h2 className="text-base font-semibold text-white">Publishing & Learning Loop</h2>
          {(overview?.pending_approvals ?? []).map((pa) => (
            <div
              key={pa.record_id}
              className="flex items-center justify-between rounded-xl border border-violet-500/40 bg-violet-500/10 p-3.5"
            >
              <div>
                <div className="text-sm font-semibold text-white">{pa.title}</div>
                <div className="font-mono text-[10px] text-violet-300">
                  {pa.privacy_status} · {pa.approval.requested_action}
                </div>
              </div>
              <button
                disabled={busy}
                onClick={() => handleApprovePublish(pa.record_id)}
                className="inline-flex items-center gap-1 rounded-lg bg-emerald-500/25 px-3 py-1.5 text-xs font-medium text-emerald-200 hover:bg-emerald-500/40"
              >
                <CheckCircle2 className="h-3.5 w-3.5" /> Approve & Publish
              </button>
            </div>
          ))}
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            {(overview?.publishing_records ?? []).map((rec) => (
              <div key={rec.id} className="sakhr-elevated p-3">
                <div className="truncate text-xs font-semibold text-white">{rec.title}</div>
                <div className="mt-1 flex items-center justify-between font-mono text-[10px] text-slate-400">
                  <span>{rec.status}</span>
                  <span>{rec.privacy_status}</span>
                </div>
              </div>
            ))}
          </div>

          {(overview?.recommendations ?? []).length > 0 && (
            <div className="space-y-2 border-t border-slate-800 pt-3">
              <div className="font-mono text-[11px] uppercase text-cyan-300">
                Latest Cohort Recommendations
              </div>
              {overview?.recommendations.slice(0, 2).map((rec) => (
                <div key={rec.id} className="sakhr-elevated p-3 text-xs">
                  <div className="font-semibold text-white">{rec.cycle_label}</div>
                  <div className="mt-1 text-slate-300">{rec.findings.join(" · ")}</div>
                  <div className="mt-1 text-[10px] text-slate-400">{rec.confidence_note}</div>
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
