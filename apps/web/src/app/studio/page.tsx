"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Clapperboard,
  Cpu,
  Download,
  Film,
  Image as ImageIcon,
  Layers,
  Mic,
  Play,
  Save,
  Sparkles,
  UserCheck,
  Wand2,
} from "lucide-react";
import { sakhrApi, studioAssetContentUrl } from "@/lib/api";
import type {
  StudioBundleStatus,
  StudioConsoleSummary,
  StudioProjectSummary,
  SystemCapabilitiesResponse,
} from "@/lib/types";
import { CapabilityBadge } from "@/components/CapabilityBadge";
import { useSakhrTheme } from "@/components/ThemeProvider";

const STUDIO_TABS = ["Story", "Visual", "Video", "Audio", "Film"] as const;
type StudioTab = (typeof STUDIO_TABS)[number];

export default function StudioWorkspacePage() {
  const { pushToast } = useSakhrTheme();
  const [summary, setSummary] = useState<StudioConsoleSummary | null>(null);
  const [caps, setCaps] = useState<SystemCapabilitiesResponse | null>(null);
  const [activeTab, setActiveTab] = useState<StudioTab>("Story");
  const [selectedProjectId, setSelectedProjectId] = useState<string>("");
  const [selectedSceneId, setSelectedSceneId] = useState<string>("");
  const [selectedShotId, setSelectedShotId] = useState<string>("");

  const [title, setTitle] = useState("Kepler Telemetry Echo");
  const [prompt, setPrompt] = useState(
    "A lone orbital relay specialist decodes a recursive signal emanating from a dead Lagrange probe.",
  );
  const [durationSec, setDurationSec] = useState(24);

  const [editSceneTitle, setEditSceneTitle] = useState("");
  const [editBeat, setEditBeat] = useState("");
  const [editScreenplay, setEditScreenplay] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [savingScene, setSavingScene] = useState(false);
  const [exportingPacket, setExportingPacket] = useState(false);

  const loadData = useCallback(async () => {
    try {
      const [sum, cap] = await Promise.all([
        sakhrApi.getStudioSummary(),
        sakhrApi.getStudioCapabilities(),
      ]);
      setSummary(sum);
      setCaps(cap);
      if (sum.projects.length > 0 && !selectedProjectId) {
        const first = sum.projects[0];
        setSelectedProjectId(first.project_id);
        if (first.scenes.length > 0) {
          setSelectedSceneId(first.scenes[0].scene_id);
          if (first.scenes[0].shots.length > 0) {
            setSelectedShotId(first.scenes[0].shots[0].shot_id);
          }
        }
      }
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Studio Load Error",
        detail: err instanceof Error ? err.message : "Backend unavailable",
      });
    }
  }, [pushToast, selectedProjectId]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const activeProject: StudioProjectSummary | null = useMemo(() => {
    if (!summary?.projects.length) return null;
    return (
      summary.projects.find((p) => p.project_id === selectedProjectId) ?? summary.projects[0]
    );
  }, [summary, selectedProjectId]);

  const activeScene = useMemo(() => {
    if (!activeProject?.scenes.length) return null;
    return (
      activeProject.scenes.find((s) => s.scene_id === selectedSceneId) ?? activeProject.scenes[0]
    );
  }, [activeProject, selectedSceneId]);

  useEffect(() => {
    if (activeScene) {
      setEditSceneTitle(activeScene.title);
      setEditBeat(activeScene.dramatic_beat);
      setEditScreenplay(activeScene.screenplay_text);
      if (activeScene.shots.length > 0 && !activeScene.shots.some((sh) => sh.shot_id === selectedShotId)) {
        setSelectedShotId(activeScene.shots[0].shot_id);
      }
    }
  }, [activeScene, selectedShotId]);

  const latestBundle: StudioBundleStatus | null = useMemo(() => {
    if (!summary?.bundles.length) return null;
    if (activeProject) {
      const match = summary.bundles.find((b) => b.project_id === activeProject.project_id);
      if (match) return match;
    }
    return summary.bundles[0];
  }, [summary, activeProject]);

  const projectAssets = activeProject?.assets ?? [];
  const audioAssets = projectAssets.filter((a) =>
    ["audio_stem", "tts_voice", "music_sfx", "audio", "narration_wav", "ambient_wav"].includes(
      a.asset_type.toLowerCase(),
    ) || a.file_path.endsWith(".wav"),
  );
  const imageAssets = projectAssets.filter(
    (a) =>
      ["keyframe_plate", "thumbnail", "image"].includes(a.asset_type.toLowerCase()) ||
      /\.(png|jpg|jpeg|webp)$/i.test(a.file_path),
  );

  const handleGenerateBlueprint = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    try {
      const res = await sakhrApi.generateBlueprint({
        project_title: title,
        prompt,
        target_format: "short_film",
        target_duration_seconds: durationSec,
      });
      const newPid = String(
        (res.scene_database as { manifest?: { project_id?: string } })?.manifest?.project_id || "",
      );
      pushToast({ kind: "success", title: "SceneDatabase Generated", detail: newPid });
      await loadData();
      if (newPid) setSelectedProjectId(newPid);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Blueprint Generation Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleSaveSceneInline = async () => {
    if (!activeProject || !activeScene) return;
    setSavingScene(true);
    try {
      await sakhrApi.updateSceneInline(activeProject.project_id, activeScene.scene_id, {
        title: editSceneTitle,
        dramatic_beat: editBeat,
        screenplay_text: editScreenplay,
      });
      pushToast({ kind: "success", title: "Scene Saved", detail: editSceneTitle });
      await loadData();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Scene Save Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setSavingScene(false);
    }
  };

  const handleReorderShot = async (shotId: string, direction: -1 | 1) => {
    if (!activeProject || !activeScene) return;
    const ids = activeScene.shots.map((s) => s.shot_id);
    const idx = ids.indexOf(shotId);
    const targetIdx = idx + direction;
    if (idx < 0 || targetIdx < 0 || targetIdx >= ids.length) return;
    const next = [...ids];
    [next[idx], next[targetIdx]] = [next[targetIdx], next[idx]];
    try {
      await sakhrApi.reorderSceneShots(activeProject.project_id, activeScene.scene_id, next);
      pushToast({ kind: "info", title: "Timeline Order Updated" });
      await loadData();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Reorder Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleProduceBundle = async () => {
    setSubmitting(true);
    try {
      const bundle = await sakhrApi.submitProductionBundle({
        idempotency_key: `webos-bundle-${Date.now()}`,
        project_title: title,
        prompt,
        target_format: "short_film",
        target_duration_seconds: durationSec,
        commercial_required: true,
        require_human_approval: true,
      });
      pushToast({
        kind: "success",
        title: "Production Bundle Processed",
        detail: `State: ${bundle.state} (${bundle.shot_progress.completed_shots}/${bundle.shot_progress.total_shots} shots)`,
      });
      await loadData();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Bundle Production Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handleExportGpuPacket = async () => {
    if (!latestBundle) return;
    setExportingPacket(true);
    try {
      const res = await sakhrApi.exportWorkerPacket(latestBundle.bundle_job_id);
      pushToast({
        kind: "info",
        title: "GPUWorkerPacket Exported",
        detail: `Saved to ${res.output_path} for Colab/Kaggle execution`,
      });
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Worker Packet Export Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setExportingPacket(false);
    }
  };

  const gpuStatus =
    caps?.capabilities.find((c) => c.id === "gpu_video_diffusion")?.status ??
    "EXTERNAL_GPU_REQUIRED";
  const llmStatus =
    caps?.capabilities.find((c) => c.id === "llm_narrative")?.status ?? "CREDENTIALS_REQUIRED";

  const selectedShot =
    activeScene?.shots.find((sh) => sh.shot_id === selectedShotId) ?? activeScene?.shots[0] ?? null;

  return (
    <div className="space-y-4">
      {/* Studio Sub-Navigation Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-1.5 rounded-xl border border-slate-800 bg-surface p-1">
          {STUDIO_TABS.map((tab) => (
            <button
              key={tab}
              onClick={() => setActiveTab(tab)}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-medium transition ${
                activeTab === tab
                  ? "bg-gradient-to-r from-sky-500/30 to-violet-500/30 text-white shadow"
                  : "text-slate-400 hover:text-slate-200"
              }`}
            >
              {tab}
            </button>
          ))}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1.5 text-xs text-slate-400">
            <span>LLM:</span>
            <CapabilityBadge status={llmStatus} compact />
          </div>
          <div className="flex items-center gap-1.5 text-xs text-slate-400">
            <span>Diffusion GPU:</span>
            <CapabilityBadge status={gpuStatus} compact />
          </div>
          {summary && summary.projects.length > 0 && (
            <select
              value={activeProject?.project_id || ""}
              onChange={(e) => {
                setSelectedProjectId(e.target.value);
                const proj = summary.projects.find((p) => p.project_id === e.target.value);
                if (proj?.scenes[0]) setSelectedSceneId(proj.scenes[0].scene_id);
              }}
              className="rounded-xl border border-slate-700 bg-surface px-3 py-1.5 text-xs text-slate-100"
            >
              {summary.projects.map((p) => (
                <option key={p.project_id} value={p.project_id}>
                  {p.title} ({p.scenes.length} scenes)
                </option>
              ))}
            </select>
          )}
        </div>
      </div>

      {/* 3-Pane Studio Workspace */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left Pane: Project Creator + Inline Script Editor */}
        <section className="sakhr-panel flex flex-col gap-4 p-4 lg:col-span-4">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
              <Clapperboard className="h-4 w-4 text-sky-400" />
              {activeTab} & Screenplay Deck
            </h2>
            <span className="font-mono text-[10px] text-slate-400">
              {activeProject?.project_id || "NO PROJECT"}
            </span>
          </div>

          <form onSubmit={handleGenerateBlueprint} className="space-y-3 border-b border-slate-800 pb-4">
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Project Title"
              required
              minLength={2}
              className="w-full rounded-xl border border-slate-700/80 bg-canvas px-3 py-2 text-xs text-white focus:border-sky-400 focus:outline-none"
            />
            <textarea
              value={prompt}
              onChange={(e) => setPrompt(e.target.value)}
              rows={2}
              required
              minLength={10}
              className="w-full rounded-xl border border-slate-700/80 bg-canvas px-3 py-2 text-xs text-slate-200 focus:border-sky-400 focus:outline-none"
            />
            <div className="flex items-center gap-2">
              <label className="flex items-center gap-2 text-xs text-slate-400">
                <span>Duration (s)</span>
                <input
                  type="number"
                  min={15}
                  max={600}
                  value={durationSec}
                  onChange={(e) => setDurationSec(Number(e.target.value))}
                  className="w-16 rounded-lg border border-slate-700 bg-canvas px-2 py-1 text-xs text-white"
                />
              </label>
              <button
                type="submit"
                disabled={submitting}
                className="ml-auto inline-flex items-center gap-1.5 rounded-xl bg-sky-500/20 px-3 py-1.5 text-xs font-medium text-sky-200 hover:bg-sky-500/30 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" /> Blueprint
              </button>
              <button
                type="button"
                disabled={submitting}
                onClick={handleProduceBundle}
                className="inline-flex items-center gap-1.5 rounded-xl bg-violet-500/25 px-3 py-1.5 text-xs font-medium text-violet-200 hover:bg-violet-500/35 disabled:opacity-50"
              >
                <Wand2 className="h-3.5 w-3.5" /> Produce QA
              </button>
            </div>
          </form>

          {/* Scene Selector + Inline Editable Screenplay */}
          {activeProject ? (
            <div className="space-y-3 overflow-y-auto">
              <div className="flex flex-wrap gap-1.5">
                {activeProject.scenes.map((sc) => (
                  <button
                    key={sc.scene_id}
                    onClick={() => setSelectedSceneId(sc.scene_id)}
                    className={`rounded-lg border px-2.5 py-1 font-mono text-[11px] ${
                      activeScene?.scene_id === sc.scene_id
                        ? "border-sky-400 bg-sky-500/20 text-white"
                        : "border-slate-700 text-slate-400 hover:text-slate-200"
                    }`}
                  >
                    S{sc.scene_number}: {sc.title}
                  </button>
                ))}
              </div>
              {activeScene && (
                <div className="sakhr-elevated space-y-2 p-3">
                  <div className="flex items-center justify-between gap-2">
                    <input
                      value={editSceneTitle}
                      onChange={(e) => setEditSceneTitle(e.target.value)}
                      className="flex-1 rounded-lg border border-slate-700 bg-canvas px-2 py-1 text-xs font-semibold text-white"
                    />
                    <button
                      disabled={savingScene}
                      onClick={handleSaveSceneInline}
                      className="inline-flex items-center gap-1 rounded-lg bg-emerald-500/20 px-2.5 py-1 text-[11px] font-medium text-emerald-200 hover:bg-emerald-500/30"
                    >
                      <Save className="h-3 w-3" /> {savingScene ? "Saving" : "Save"}
                    </button>
                  </div>
                  <input
                    value={editBeat}
                    onChange={(e) => setEditBeat(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-canvas px-2 py-1 font-mono text-[11px] text-sky-300"
                  />
                  <textarea
                    rows={7}
                    value={editScreenplay}
                    onChange={(e) => setEditScreenplay(e.target.value)}
                    className="w-full rounded-lg border border-slate-700 bg-canvas p-2 font-mono text-xs leading-relaxed text-slate-200"
                  />
                </div>
              )}
            </div>
          ) : (
            <div className="text-xs text-slate-500">
              Generate a blueprint to edit screenplay scenes and shot prompts.
            </div>
          )}
        </section>

        {/* Center Pane: Tab-Aware 16:9 Preview Monitor / Visual / Audio Deck */}
        <section className="sakhr-panel sakhr-glow-primary flex flex-col justify-between p-4 lg:col-span-5">
          <div>
            <div className="mb-3 flex items-center justify-between">
              <span className="flex items-center gap-2 text-sm font-semibold text-white">
                <Film className="h-4 w-4 text-sky-400" />{" "}
                {activeTab === "Visual"
                  ? "Visual Storyboard & Keyframe Plates"
                  : activeTab === "Audio"
                    ? "Audio Stems & Dialogue Monitor"
                    : "16:9 Master Preview Monitor"}
              </span>
              {latestBundle && (
                <span className="rounded-full border border-slate-700 px-2.5 py-0.5 font-mono text-[10px] text-slate-300">
                  {latestBundle.bundle_job_id} · {latestBundle.state}
                </span>
              )}
            </div>

            {activeTab === "Visual" ? (
              <div className="space-y-3">
                {imageAssets.length > 0 && (
                  <div className="grid grid-cols-2 gap-2">
                    {imageAssets.slice(0, 4).map((img) => (
                      <img
                        key={img.asset_id}
                        src={studioAssetContentUrl(img.asset_id)}
                        alt={img.asset_type}
                        className="aspect-video w-full rounded-lg border border-slate-800 object-cover"
                      />
                    ))}
                  </div>
                )}
                <div className="space-y-2 max-h-64 overflow-y-auto">
                  {(activeScene?.shots ?? []).map((sh) => (
                    <div key={sh.shot_id} className="sakhr-elevated p-3 text-xs">
                      <div className="flex items-center justify-between font-mono text-[10px] text-sky-300">
                        <span className="flex items-center gap-1">
                          <ImageIcon className="h-3 w-3" /> {sh.shot_id} · {sh.shot_type}
                        </span>
                        <span>{sh.camera_movement}</span>
                      </div>
                      <p className="mt-1 text-slate-200">{sh.visual_prompt}</p>
                    </div>
                  ))}
                </div>
              </div>
            ) : activeTab === "Audio" ? (
              <div className="space-y-3">
                {audioAssets.length > 0 ? (
                  audioAssets.map((aud) => (
                    <div key={aud.asset_id} className="sakhr-elevated space-y-2 p-3">
                      <div className="flex justify-between font-mono text-[11px] text-emerald-300">
                        <span>{aud.asset_type}</span>
                        <span>{aud.model_id || "sakhr-local"}</span>
                      </div>
                      <audio
                        controls
                        className="w-full"
                        src={studioAssetContentUrl(aud.asset_id)}
                      />
                    </div>
                  ))
                ) : (
                  <div className="sakhr-elevated p-4 text-xs text-slate-400">
                    No audio stem files rendered yet. Click &quot;Produce QA&quot; to synthesize narration and ambient WAV stems.
                  </div>
                )}
                {selectedShot && (
                  <div className="sakhr-elevated p-3 text-xs">
                    <div className="font-mono text-[10px] text-emerald-300">
                      ACTIVE SHOT CUES · {selectedShot.shot_id}
                    </div>
                    <p className="mt-1 text-slate-200">
                      {selectedShot.dialogue_or_narration || "Ambient atmospheric bed"}
                    </p>
                  </div>
                )}
              </div>
            ) : (
              <div className="relative aspect-video w-full overflow-hidden rounded-xl border border-slate-800 bg-black/80">
                {latestBundle?.final_video_asset_id ? (
                  <video
                    controls
                    className="h-full w-full object-contain"
                    src={studioAssetContentUrl(latestBundle.final_video_asset_id)}
                  />
                ) : (
                  <div className="flex h-full flex-col items-center justify-center p-6 text-center">
                    <Play className="mb-2 h-10 w-10 text-sky-400/60" />
                    <div className="text-sm font-medium text-slate-200">
                      {selectedShot
                        ? `${selectedShot.shot_id} · ${selectedShot.shot_type}`
                        : activeScene
                          ? activeScene.title
                          : "Monitor Standby"}
                    </div>
                    <p className="mt-1 max-w-sm text-xs text-slate-400">
                      {selectedShot?.visual_prompt ||
                        "Click 'Produce QA' to render CPU/FFmpeg preview plates or export a GPUWorkerPacket."}
                    </p>
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800 pt-3">
            <div className="flex items-center gap-3 text-xs text-slate-400">
              <span>
                {latestBundle
                  ? `Shots: ${latestBundle.shot_progress.completed_shots}/${latestBundle.shot_progress.total_shots} · QA: ${
                      latestBundle.qa_passed === true
                        ? "PASSED"
                        : latestBundle.qa_passed === false
                          ? "FAILED"
                          : "PENDING"
                    }`
                  : "No active bundle yet"}
              </span>
              {latestBundle?.srt_asset_id && (
                <a
                  href={studioAssetContentUrl(latestBundle.srt_asset_id)}
                  target="_blank"
                  rel="noreferrer"
                  className="font-mono text-[11px] text-sky-400 hover:underline"
                >
                  View SRT
                </a>
              )}
            </div>
            <button
              disabled={!latestBundle || exportingPacket}
              onClick={handleExportGpuPacket}
              className="inline-flex items-center gap-1.5 rounded-xl border border-fuchsia-500/40 bg-fuchsia-500/15 px-3 py-1.5 text-xs font-medium text-fuchsia-200 hover:bg-fuchsia-500/25 disabled:opacity-40"
            >
              <Download className="h-3.5 w-3.5" />
              Export GPUWorkerPacket
            </button>
          </div>
        </section>

        {/* Right Pane: Character & Environment Continuity Cards */}
        <section className="sakhr-panel space-y-3 p-4 lg:col-span-3">
          <div className="flex items-center justify-between">
            <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
              <UserCheck className="h-4 w-4 text-emerald-400" /> Continuity Bible
            </h2>
            <span className="font-mono text-[10px] text-slate-400">
              {activeProject?.continuity_anchors.length ?? 0} anchors
            </span>
          </div>

          {activeProject ? (
            <div className="space-y-2.5 overflow-y-auto">
              {activeProject.characters.map((c) => (
                <div key={c.character_id} className="sakhr-elevated p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-white">{c.name}</span>
                    <span className="rounded bg-sky-500/15 px-1.5 py-0.5 font-mono text-[10px] text-sky-300">
                      {c.role}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-slate-400">{c.visual_description}</p>
                </div>
              ))}
              {activeProject.environments.map((env) => (
                <div key={env.environment_id} className="sakhr-elevated p-3">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-semibold text-cyan-200">{env.name}</span>
                    <span className="font-mono text-[10px] text-slate-400">
                      {env.setting_type}
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] text-slate-400">{env.lighting_palette}</p>
                </div>
              ))}
            </div>
          ) : (
            <div className="text-xs text-slate-500">No continuity bible loaded.</div>
          )}
        </section>
      </div>

      {/* Bottom Multi-Track Film Timeline with Shot Scrubbing & Reordering */}
      <section className="sakhr-panel p-4">
        <div className="mb-3 flex items-center justify-between">
          <h3 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <Layers className="h-4 w-4 text-violet-400" /> Interactive Multi-Track Film Timeline
          </h3>
          <span className="font-mono text-[10px] text-slate-400">
            {activeScene?.title || "All Scenes"} · {activeScene?.shots.length ?? 0} shots in active scene
          </span>
        </div>

        <div className="space-y-2 overflow-x-auto">
          <div className="flex items-center gap-2">
            <div className="w-24 shrink-0 font-mono text-[10px] uppercase text-sky-300">
              V1 · Shots
            </div>
            <div className="flex flex-1 gap-1.5">
              {(activeScene?.shots ?? []).map((shot, idx) => (
                <div
                  key={shot.shot_id}
                  onClick={() => setSelectedShotId(shot.shot_id)}
                  style={{ minWidth: `${Math.max(120, shot.duration_seconds * 12)}px` }}
                  className={`cursor-pointer rounded-lg border px-2.5 py-2 transition ${
                    selectedShot?.shot_id === shot.shot_id
                      ? "border-sky-300 bg-sky-500/25 ring-1 ring-sky-400"
                      : "border-sky-500/40 bg-sky-500/15"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1 font-mono text-[10px] font-semibold text-sky-200">
                    <span className="truncate">
                      #{shot.shot_number} {shot.shot_id}
                    </span>
                    <span className="flex items-center gap-0.5">
                      <button
                        type="button"
                        disabled={idx === 0}
                        onClick={(e) => {
                          e.stopPropagation();
                          handleReorderShot(shot.shot_id, -1);
                        }}
                        className="rounded p-0.5 hover:bg-sky-400/20 disabled:opacity-30"
                        title="Move shot earlier"
                      >
                        <ArrowLeft className="h-3 w-3" />
                      </button>
                      <button
                        type="button"
                        disabled={idx === (activeScene?.shots.length ?? 1) - 1}
                        onClick={(e) => {
                          e.stopPropagation();
                          handleReorderShot(shot.shot_id, 1);
                        }}
                        className="rounded p-0.5 hover:bg-sky-400/20 disabled:opacity-30"
                        title="Move shot later"
                      >
                        <ArrowRight className="h-3 w-3" />
                      </button>
                    </span>
                  </div>
                  <div className="truncate text-[10px] text-slate-300">
                    {shot.shot_type} · {shot.duration_seconds}s
                  </div>
                </div>
              ))}
              {!activeScene && (
                <div className="rounded-lg border border-slate-800 px-3 py-2 text-xs text-slate-500">
                  Timeline tracks populate after blueprint generation.
                </div>
              )}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex w-24 shrink-0 items-center gap-1 font-mono text-[10px] uppercase text-emerald-300">
              <Mic className="h-3 w-3" /> A1 · Audio
            </div>
            <div className="flex flex-1 gap-1.5">
              {(activeScene?.shots ?? []).map((shot, idx) => (
                <div
                  key={`aud-${shot.shot_id}`}
                  style={{ minWidth: `${Math.max(120, shot.duration_seconds * 12)}px` }}
                  className="flex items-center gap-1 rounded-lg border border-emerald-500/40 bg-emerald-500/15 px-2.5 py-2"
                >
                  <div className="flex h-4 items-end gap-0.5">
                    {[40, 80, 55, 95, 65, 45, 75].map((h, i) => (
                      <span
                        key={i}
                        style={{ height: `${((h + idx * 13) % 85) + 15}%` }}
                        className="w-1 rounded-full bg-emerald-400/80"
                      />
                    ))}
                  </div>
                  <span className="ml-1 truncate font-mono text-[10px] text-emerald-200">
                    {shot.audio_cues[0] || "narration"}
                  </span>
                </div>
              ))}
            </div>
          </div>

          <div className="flex items-center gap-2">
            <div className="flex w-24 shrink-0 items-center gap-1 font-mono text-[10px] uppercase text-fuchsia-300">
              <Cpu className="h-3 w-3" /> AI · Layer
            </div>
            <div className="flex flex-1 gap-1.5">
              {(activeProject?.continuity_anchors ?? []).map((anc) => (
                <div
                  key={`ai-${anc.shot_id}`}
                  className="min-w-[120px] rounded-lg border border-fuchsia-500/40 bg-gradient-to-r from-violet-500/20 to-fuchsia-500/20 px-2.5 py-1.5"
                >
                  <div className="truncate font-mono text-[10px] text-fuchsia-200">
                    Anchor · {anc.shot_id}
                  </div>
                  <div className="truncate text-[10px] text-slate-300">
                    {anc.primary_character_id || anc.environment_id}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
