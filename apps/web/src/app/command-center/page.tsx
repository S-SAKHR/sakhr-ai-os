"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Cpu,
  Film,
  RefreshCw,
  ShieldCheck,
  XCircle,
  Youtube,
} from "lucide-react";
import { sakhrApi } from "@/lib/api";
import type {
  StudioConsoleSummary,
  SystemCapabilitiesResponse,
  YouTubeConsoleOverview,
} from "@/lib/types";
import { CapabilityBadge } from "@/components/CapabilityBadge";
import { useSakhrTheme } from "@/components/ThemeProvider";

export default function CommandCenterPage() {
  const { pushToast } = useSakhrTheme();
  const [studio, setStudio] = useState<StudioConsoleSummary | null>(null);
  const [youtube, setYoutube] = useState<YouTubeConsoleOverview | null>(null);
  const [studioCaps, setStudioCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [ytCaps, setYtCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [reviewer, setReviewer] = useState("studio_director");
  const [busyApprovalId, setBusyApprovalId] = useState<string | null>(null);

  const loadAll = useCallback(async () => {
    setLoading(true);
    const [sRes, yRes, scRes, ycRes] = await Promise.allSettled([
      sakhrApi.getStudioSummary(),
      sakhrApi.getYoutubeOverview(),
      sakhrApi.getStudioCapabilities(),
      sakhrApi.getYoutubeCapabilities(),
    ]);
    if (sRes.status === "fulfilled") setStudio(sRes.value);
    if (yRes.status === "fulfilled") setYoutube(yRes.value);
    if (scRes.status === "fulfilled") setStudioCaps(scRes.value);
    if (ycRes.status === "fulfilled") setYtCaps(ycRes.value);
    setLoading(false);
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleDecision = async (approveUrl: string, approvalId: string, approved: boolean) => {
    setBusyApprovalId(approvalId);
    try {
      await sakhrApi.decideStudioApproval(approveUrl, {
        approved,
        reviewer,
        decision_notes: approved ? "Approved from Command Center" : "Rejected from Command Center",
      });
      pushToast({
        kind: approved ? "success" : "warning",
        title: approved ? "Approval Granted" : "Approval Rejected",
        detail: `Gate ${approvalId} updated.`,
      });
      await loadAll();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Approval Action Failed",
        detail: err instanceof Error ? err.message : "Unknown error",
      });
    } finally {
      setBusyApprovalId(null);
    }
  };

  const pendingStudio = studio?.approval_queue ?? [];
  const pendingYoutube = youtube?.pending_approvals ?? [];
  const totalLive = (studioCaps?.summary.live ?? 0) + (ytCaps?.summary.live ?? 0);
  const totalCreds =
    (studioCaps?.summary.credentials_required ?? 0) + (ytCaps?.summary.credentials_required ?? 0);

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-white">
            SAKHR Command Center
          </h1>
          <p className="text-sm text-slate-400">
            Unified telemetry across Sci-Fi Studio, YouTube Operations, and Cloud Agents.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            value={reviewer}
            onChange={(e) => setReviewer(e.target.value)}
            placeholder="Operator ID"
            className="rounded-xl border border-slate-700/80 bg-surface px-3 py-2 text-xs text-slate-100 focus:border-sky-400 focus:outline-none"
          />
          <button
            onClick={loadAll}
            className="inline-flex items-center gap-2 rounded-xl border border-sky-500/40 bg-sky-500/15 px-3.5 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/25"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* KPI Strip */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="sakhr-panel sakhr-glow-primary p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Studio Projects</span>
            <Film className="h-4 w-4 text-sky-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-white">
            {studio?.projects.length ?? "—"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {studio?.bundles.length ?? 0} production bundles tracked
          </div>
        </div>

        <div className="sakhr-panel sakhr-glow-violet p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Pending Human Gates</span>
            <ShieldCheck className="h-4 w-4 text-violet-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-white">
            {pendingStudio.length + pendingYoutube.length}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {pendingStudio.length} studio · {pendingYoutube.length} youtube
          </div>
        </div>

        <div className="sakhr-panel p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>YouTube Channels</span>
            <Youtube className="h-4 w-4 text-cyan-400" />
          </div>
          <div className="mt-2 text-3xl font-bold text-white">
            {youtube?.channels.length ?? "—"}
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {youtube?.strategies.length ?? 0} active strategy briefs
          </div>
        </div>

        <div className="sakhr-panel p-4">
          <div className="flex items-center justify-between text-xs text-slate-400">
            <span>Cloud Capabilities</span>
            <Cpu className="h-4 w-4 text-emerald-400" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="text-3xl font-bold text-emerald-300">{totalLive}</span>
            <span className="text-xs font-mono text-slate-400">LIVE</span>
            <span className="text-lg font-semibold text-amber-300">{totalCreds}</span>
            <span className="text-xs font-mono text-slate-400">CREDS</span>
          </div>
          <div className="mt-1 text-xs text-slate-400">
            {studioCaps?.summary.external_gpu_required ?? 0} external GPU gated
          </div>
        </div>
      </div>

      {/* Glowing Workflow Routing Map */}
      <section className="sakhr-panel sakhr-glow-primary p-5">
        <div className="mb-4 flex items-center justify-between">
          <div>
            <h2 className="text-sm font-semibold uppercase tracking-wider text-sky-300">
              Autonomous Creative Routing Topology
            </h2>
            <p className="text-xs text-slate-400">
              Live dataflow from Research Radar through Sci-Fi Studio QA to YouTube Publishing.
            </p>
          </div>
          <Link
            href="/agents"
            className="inline-flex items-center gap-1.5 rounded-lg border border-violet-500/40 bg-violet-500/15 px-3 py-1.5 text-xs text-violet-200 hover:bg-violet-500/25"
          >
            Open Visual DAG <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-5">
          {[
            {
              step: "01 · Research",
              title: "arXiv & RSS Radar",
              status: "LIVE",
              href: "/research",
              glow: "border-sky-500/40 bg-sky-500/10",
            },
            {
              step: "02 · Narrative",
              title: "Story & Continuity DB",
              status: studioCaps ? "LIVE" : "CREDENTIALS_REQUIRED",
              href: "/studio",
              glow: "border-cyan-500/40 bg-cyan-500/10",
            },
            {
              step: "03 · Compute",
              title: "GPU Video / CPU Plates",
              status:
                studioCaps?.capabilities.find((c) => c.id === "gpu_video_diffusion")?.status ??
                "EXTERNAL_GPU_REQUIRED",
              href: "/studio",
              glow: "border-fuchsia-500/40 bg-fuchsia-500/10",
            },
            {
              step: "04 · Human Gate",
              title: `${pendingStudio.length + pendingYoutube.length} Awaiting Review`,
              status: "LIVE",
              href: "#approval-queue",
              glow: "border-violet-500/40 bg-violet-500/10",
            },
            {
              step: "05 · Distribution",
              title: "YouTube Ops & Learning",
              status:
                ytCaps?.capabilities.find((c) => c.id === "youtube_live_publish")?.status ??
                "CREDENTIALS_REQUIRED",
              href: "/youtube",
              glow: "border-emerald-500/40 bg-emerald-500/10",
            },
          ].map((node) => (
            <Link
              key={node.step}
              href={node.href}
              className={`group rounded-xl border p-3.5 transition hover:scale-[1.01] ${node.glow}`}
            >
              <div className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                {node.step}
              </div>
              <div className="mt-1 text-sm font-semibold text-white group-hover:text-sky-300">
                {node.title}
              </div>
              <div className="mt-3">
                <CapabilityBadge status={node.status} compact />
              </div>
            </Link>
          ))}
        </div>
      </section>

      {/* Approval Queue + Agent Health & System Alerts */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3" id="approval-queue">
        <section className="sakhr-panel p-5 lg:col-span-2">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold text-white">Human Approval Queue</h2>
            <span className="font-mono text-xs text-slate-400">
              {pendingStudio.length} studio gates
            </span>
          </div>

          {pendingStudio.length === 0 ? (
            <div className="sakhr-elevated flex items-center gap-3 p-4 text-sm text-slate-400">
              <CheckCircle2 className="h-5 w-5 text-emerald-400" />
              All Studio approval gates are resolved. Submit a production job or bundle in Studio to queue a new gate.
            </div>
          ) : (
            <div className="space-y-3">
              {pendingStudio.map((item) => (
                <div
                  key={item.approval.approval_id}
                  className="sakhr-elevated flex flex-col gap-3 p-4 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div>
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-violet-500/20 px-2 py-0.5 font-mono text-[10px] uppercase text-violet-300">
                        {item.kind} · {item.stage}
                      </span>
                      <span className="font-mono text-xs text-slate-400">{item.target_id}</span>
                    </div>
                    <div className="mt-1 text-sm font-medium text-white">
                      {item.approval.requested_action}
                    </div>
                    <div className="text-xs text-slate-400">{item.approval.reason}</div>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      disabled={busyApprovalId === item.approval.approval_id}
                      onClick={() =>
                        handleDecision(item.approve_url, item.approval.approval_id, true)
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-500/20 px-3 py-1.5 text-xs font-medium text-emerald-300 hover:bg-emerald-500/30 disabled:opacity-50"
                    >
                      <CheckCircle2 className="h-3.5 w-3.5" /> Approve
                    </button>
                    <button
                      disabled={busyApprovalId === item.approval.approval_id}
                      onClick={() =>
                        handleDecision(item.approve_url, item.approval.approval_id, false)
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg bg-rose-500/20 px-3 py-1.5 text-xs font-medium text-rose-300 hover:bg-rose-500/30 disabled:opacity-50"
                    >
                      <XCircle className="h-3.5 w-3.5" /> Reject
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* System Alerts & Readiness */}
        <section className="sakhr-panel p-5">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-base font-semibold text-white">System Alerts & Health</h2>
            <Activity className="h-4 w-4 text-sky-400" />
          </div>
          <div className="space-y-2.5">
            {studioCaps === null && (
              <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3 text-xs text-rose-200">
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle className="h-4 w-4" /> Studio API Unreachable
                </div>
                <p className="mt-1 opacity-80">
                  Start sakhr-sci-fi-studio on port 8001 or configure NEXT_PUBLIC_STUDIO_API_URL.
                </p>
              </div>
            )}
            {ytCaps === null && (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
                <div className="flex items-center gap-2 font-semibold">
                  <AlertTriangle className="h-4 w-4" /> YouTube Manager Unreachable
                </div>
                <p className="mt-1 opacity-80">
                  Start sakhr-youtube-manager on port 8002 or configure NEXT_PUBLIC_YOUTUBE_API_URL.
                </p>
              </div>
            )}
            {[...(studioCaps?.capabilities ?? []), ...(ytCaps?.capabilities ?? [])]
              .filter((c) => c.status !== "LIVE")
              .slice(0, 6)
              .map((cap) => (
                <div key={`${cap.id}-${cap.provider}`} className="sakhr-elevated p-3">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-medium text-slate-200">{cap.name}</span>
                    <CapabilityBadge status={cap.status} compact />
                  </div>
                  <p className="mt-1 text-[11px] text-slate-400">{cap.detail}</p>
                </div>
              ))}
          </div>
        </section>
      </div>
    </div>
  );
}
