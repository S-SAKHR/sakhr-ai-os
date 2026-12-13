"use client";

import React from "react";
import { Palette, RotateCcw, Save } from "lucide-react";
import { THEME_PRESETS } from "@/design-system/presets";
import { useSakhrTheme } from "@/components/ThemeProvider";
import type { DesignProfile } from "@/lib/types";

export function DesignStudioPanel() {
  const {
    profile,
    saving,
    updateTokens,
    selectThemeMode,
    updateProfileName,
    persistProfile,
    resetToDefaults,
  } = useSakhrTheme();

  const t = profile.tokens;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <Palette className="h-6 w-6 text-sky-400" /> Hybrid Design Studio
          </h1>
          <p className="text-sm text-slate-400">
            Live CSS token customizer persisted to FastAPI DesignProfile storage.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={resetToDefaults}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-700 bg-surface px-3 py-2 text-xs text-slate-300 hover:text-white"
          >
            <RotateCcw className="h-3.5 w-3.5" /> Reset
          </button>
          <button
            disabled={saving}
            onClick={persistProfile}
            className="inline-flex items-center gap-1.5 rounded-xl bg-sky-500/25 px-4 py-2 text-xs font-semibold text-sky-100 hover:bg-sky-500/35 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" /> {saving ? "Saving..." : "Save Profile"}
          </button>
        </div>
      </div>

      {/* Theme Mode Presets */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
        {(Object.keys(THEME_PRESETS) as Array<DesignProfile["theme_mode"]>).map((mode) => {
          const preset = THEME_PRESETS[mode];
          const active = profile.theme_mode === mode;
          return (
            <button
              key={mode}
              onClick={() => selectThemeMode(mode)}
              className={`sakhr-panel p-4 text-left transition ${
                active ? "border-sky-400 sakhr-glow-primary" : "hover:border-slate-600"
              }`}
            >
              <div className="text-sm font-semibold text-white">{preset.label}</div>
              <p className="mt-1 text-xs text-slate-400">{preset.description}</p>
            </button>
          );
        })}
      </div>

      {/* Token Sliders & Color Pickers */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <section className="sakhr-panel space-y-4 p-5">
          <h2 className="text-sm font-semibold text-white">Palette & Surface Tokens</h2>
          <label className="block space-y-1 text-xs text-slate-300">
            <span>Profile Name</span>
            <input
              value={profile.name}
              onChange={(e) => updateProfileName(e.target.value)}
              className="w-full rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
            />
          </label>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
            {(
              [
                ["bg_canvas", "Canvas"],
                ["bg_surface", "Surface"],
                ["accent_primary", "Primary"],
                ["accent_secondary", "Secondary"],
              ] as const
            ).map(([key, label]) => (
              <label key={key} className="sakhr-elevated flex flex-col gap-2 p-2.5 text-xs">
                <span className="text-slate-300">{label}</span>
                <input
                  type="color"
                  value={t[key]}
                  onChange={(e) => updateTokens({ [key]: e.target.value })}
                  className="h-8 w-full cursor-pointer rounded bg-transparent"
                />
                <span className="font-mono text-[10px] text-slate-400">{t[key]}</span>
              </label>
            ))}
          </div>
        </section>

        <section className="sakhr-panel space-y-4 p-5">
          <h2 className="text-sm font-semibold text-white">Geometry, Glow & Density</h2>

          <label className="block space-y-1 text-xs text-slate-300">
            <div className="flex justify-between">
              <span>Border Radius</span>
              <span className="font-mono">{t.border_radius_px}px</span>
            </div>
            <input
              type="range"
              min={0}
              max={24}
              value={t.border_radius_px}
              onChange={(e) => updateTokens({ border_radius_px: Number(e.target.value) })}
              className="w-full"
            />
          </label>

          <label className="block space-y-1 text-xs text-slate-300">
            <div className="flex justify-between">
              <span>Telemetry Glow Intensity</span>
              <span className="font-mono">{t.glow_intensity.toFixed(2)}</span>
            </div>
            <input
              type="range"
              min={0}
              max={1}
              step={0.05}
              value={t.glow_intensity}
              onChange={(e) => updateTokens({ glow_intensity: Number(e.target.value) })}
              className="w-full"
            />
          </label>

          <label className="block space-y-1 text-xs text-slate-300">
            <div className="flex justify-between">
              <span>Font Scale</span>
              <span className="font-mono">{t.font_scale.toFixed(2)}x</span>
            </div>
            <input
              type="range"
              min={0.85}
              max={1.2}
              step={0.05}
              value={t.font_scale}
              onChange={(e) => updateTokens({ font_scale: Number(e.target.value) })}
              className="w-full"
            />
          </label>

          <div className="flex flex-wrap items-center gap-2 pt-1">
            {(["dark", "light"] as const).map((scheme) => (
              <button
                key={scheme}
                onClick={() =>
                  updateTokens({
                    color_scheme: scheme,
                    ...(scheme === "light"
                      ? {
                          bg_canvas: "#f1f5f9",
                          bg_surface: "#ffffff",
                          bg_elevated: "#e2e8f0",
                          text_primary: "#0f172a",
                          text_muted: "#475569",
                        }
                      : {
                          bg_canvas: "#070b14",
                          bg_surface: "#0d1424",
                          bg_elevated: "#131d33",
                          text_primary: "#f1f5f9",
                          text_muted: "#94a3b8",
                        }),
                  })
                }
                className={`rounded-lg border px-3 py-1.5 text-xs capitalize ${
                  t.color_scheme === scheme
                    ? "border-violet-400 bg-violet-500/20 text-white"
                    : "border-slate-700 text-slate-400"
                }`}
              >
                {scheme} Mode
              </button>
            ))}
            {(["compact", "comfortable", "spacious"] as const).map((d) => (
              <button
                key={d}
                onClick={() => updateTokens({ density: d })}
                className={`rounded-lg border px-3 py-1.5 text-xs capitalize ${
                  t.density === d
                    ? "border-sky-400 bg-sky-500/20 text-white"
                    : "border-slate-700 text-slate-400"
                }`}
              >
                {d}
              </button>
            ))}
          </div>

          <div className="grid grid-cols-1 gap-3 pt-2 sm:grid-cols-2">
            <label className="block space-y-1 text-xs text-slate-300">
              <div className="flex justify-between">
                <span>Glassmorphism Blur</span>
                <span className="font-mono">{t.glass_blur_px ?? 16}px</span>
              </div>
              <input
                type="range"
                min={0}
                max={32}
                value={t.glass_blur_px ?? 16}
                onChange={(e) => updateTokens({ glass_blur_px: Number(e.target.value) })}
                className="w-full"
              />
            </label>
            <label className="flex items-center gap-2 text-xs text-slate-300">
              <input
                type="checkbox"
                checked={Boolean(t.reduced_motion)}
                onChange={(e) => updateTokens({ reduced_motion: e.target.checked })}
              />
              <span>Reduced Motion</span>
            </label>
          </div>
        </section>
      </div>
    </div>
  );
}
