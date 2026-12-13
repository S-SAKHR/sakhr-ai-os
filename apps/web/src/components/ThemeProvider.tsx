"use client";

import React, { createContext, useCallback, useContext, useEffect, useState } from "react";
import { sakhrApi } from "@/lib/api";
import type { DesignProfile, DesignTokens } from "@/lib/types";
import { DEFAULT_DESIGN_TOKENS, THEME_PRESETS } from "@/design-system/presets";

export interface ToastMessage {
  id: string;
  kind: "info" | "success" | "error" | "warning";
  title: string;
  detail?: string;
}

interface ThemeContextValue {
  profile: DesignProfile;
  loading: boolean;
  saving: boolean;
  updateTokens: (patch: Partial<DesignTokens>) => void;
  selectThemeMode: (mode: DesignProfile["theme_mode"]) => void;
  updateProfileName: (name: string) => void;
  persistProfile: () => Promise<void>;
  resetToDefaults: () => void;
  toasts: ToastMessage[];
  pushToast: (toast: Omit<ToastMessage, "id">) => void;
  dismissToast: (id: string) => void;
}

const DEFAULT_PROFILE: DesignProfile = {
  profile_id: "default",
  name: "SAKHR Hybrid Midnight",
  theme_mode: "command-midnight",
  tokens: DEFAULT_DESIGN_TOKENS,
  updated_by: "system_default",
  updated_at: new Date().toISOString(),
};

const ThemeContext = createContext<ThemeContextValue | null>(null);

function applyTokensToDom(profile: DesignProfile) {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  const t = profile.tokens;
  root.setAttribute("data-theme", profile.theme_mode);
  root.setAttribute("data-color-scheme", t.color_scheme || "dark");
  root.setAttribute("data-density", t.density);
  root.setAttribute("data-reduced-motion", String(Boolean(t.reduced_motion)));
  root.style.setProperty("--sakhr-bg-canvas", t.bg_canvas);
  root.style.setProperty("--sakhr-bg-surface", t.bg_surface);
  root.style.setProperty("--sakhr-bg-elevated", t.bg_elevated);
  root.style.setProperty("--sakhr-accent-primary", t.accent_primary);
  root.style.setProperty("--sakhr-accent-secondary", t.accent_secondary);
  root.style.setProperty("--sakhr-accent-emerald", t.accent_emerald);
  root.style.setProperty("--sakhr-accent-amber", t.accent_amber);
  root.style.setProperty("--sakhr-accent-magenta", t.accent_magenta);
  root.style.setProperty("--sakhr-text-primary", t.text_primary);
  root.style.setProperty("--sakhr-text-muted", t.text_muted);
  root.style.setProperty("--sakhr-radius", `${t.border_radius_px}px`);
  root.style.setProperty("--sakhr-glow-intensity", String(t.glow_intensity));
  root.style.setProperty("--sakhr-surface-opacity", String(t.surface_opacity));
  root.style.setProperty("--sakhr-glass-blur", `${t.glass_blur_px ?? 16}px`);
  root.style.setProperty("--sakhr-font-scale", String(t.font_scale));
}

export function ThemeProvider({ children }: { children: React.ReactNode }) {
  const [profile, setProfile] = useState<DesignProfile>(DEFAULT_PROFILE);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [toasts, setToasts] = useState<ToastMessage[]>([]);

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const pushToast = useCallback((toast: Omit<ToastMessage, "id">) => {
    const id = `toast_${Date.now()}_${Math.random().toString(36).slice(2, 6)}`;
    setToasts((prev) => [...prev.slice(-4), { ...toast, id }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 5000);
  }, []);

  useEffect(() => {
    applyTokensToDom(profile);
  }, [profile]);

  useEffect(() => {
    let active = true;
    sakhrApi
      .getDesignProfile()
      .then((loaded) => {
        if (active) {
          setProfile({
            ...loaded,
            tokens: { ...DEFAULT_DESIGN_TOKENS, ...loaded.tokens },
          });
        }
      })
      .catch(() => {
        // Keep local defaults silently on offline boot; Settings page reports backend reachability.
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const updateTokens = useCallback((patch: Partial<DesignTokens>) => {
    setProfile((prev) => ({
      ...prev,
      tokens: { ...prev.tokens, ...patch },
    }));
  }, []);

  const selectThemeMode = useCallback((mode: DesignProfile["theme_mode"]) => {
    const preset = THEME_PRESETS[mode];
    setProfile((prev) => ({
      ...prev,
      theme_mode: mode,
      tokens: { ...prev.tokens, ...(preset?.tokens ?? {}) },
    }));
  }, []);

  const updateProfileName = useCallback((name: string) => {
    setProfile((prev) => ({ ...prev, name }));
  }, []);

  const resetToDefaults = useCallback(() => {
    setProfile(DEFAULT_PROFILE);
  }, []);

  const persistProfile = useCallback(async () => {
    setSaving(true);
    try {
      const saved = await sakhrApi.saveDesignProfile({
        profile_id: profile.profile_id,
        name: profile.name,
        theme_mode: profile.theme_mode,
        tokens: profile.tokens,
      });
      setProfile(saved);
      pushToast({ kind: "success", title: "Design Profile Saved", detail: saved.name });
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Failed to save Design Profile",
        detail: err instanceof Error ? err.message : "Unknown error",
      });
    } finally {
      setSaving(false);
    }
  }, [profile, pushToast]);

  return (
    <ThemeContext.Provider
      value={{
        profile,
        loading,
        saving,
        updateTokens,
        selectThemeMode,
        updateProfileName,
        persistProfile,
        resetToDefaults,
        toasts,
        pushToast,
        dismissToast,
      }}
    >
      {children}
      {/* Global Toast Stack */}
      <div className="fixed bottom-20 right-4 z-50 flex flex-col gap-2 md:bottom-5">
        {toasts.map((t) => {
          const border =
            t.kind === "error"
              ? "border-rose-500/50 bg-rose-950/90 text-rose-100"
              : t.kind === "success"
                ? "border-emerald-500/50 bg-emerald-950/90 text-emerald-100"
                : t.kind === "warning"
                  ? "border-amber-500/50 bg-amber-950/90 text-amber-100"
                  : "border-sky-500/50 bg-slate-900/95 text-slate-100";
          return (
            <div
              key={t.id}
              className={`max-w-sm rounded-xl border px-4 py-3 shadow-2xl backdrop-blur-md ${border}`}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <div className="text-xs font-semibold uppercase tracking-wider">{t.title}</div>
                  {t.detail && <div className="mt-1 text-xs opacity-85">{t.detail}</div>}
                </div>
                <button
                  onClick={() => dismissToast(t.id)}
                  className="text-xs opacity-70 hover:opacity-100"
                  aria-label="Dismiss notification"
                >
                  ✕
                </button>
              </div>
            </div>
          );
        })}
      </div>
    </ThemeContext.Provider>
  );
}

export function useSakhrTheme() {
  const ctx = useContext(ThemeContext);
  if (!ctx) throw new Error("useSakhrTheme must be used inside ThemeProvider");
  return ctx;
}
