import type { DesignProfile, DesignTokens } from "@/lib/types";

export const DEFAULT_DESIGN_TOKENS: DesignTokens = {
  color_scheme: "dark",
  bg_canvas: "#070b14",
  bg_surface: "#0d1424",
  bg_elevated: "#131d33",
  accent_primary: "#38bdf8",
  accent_secondary: "#8b5cf6",
  accent_emerald: "#10b981",
  accent_amber: "#f59e0b",
  accent_magenta: "#ec4899",
  text_primary: "#f1f5f9",
  text_muted: "#94a3b8",
  border_radius_px: 12,
  glow_intensity: 0.65,
  surface_opacity: 0.88,
  glass_blur_px: 16,
  density: "comfortable",
  font_scale: 1.0,
  reduced_motion: false,
};

export const THEME_PRESETS: Record<
  DesignProfile["theme_mode"],
  { label: string; description: string; tokens: Partial<DesignTokens> }
> = {
  "command-midnight": {
    label: "Command Midnight",
    description: "Deep midnight slate with sky-cyan & electric-violet telemetry accents.",
    tokens: {
      bg_canvas: "#070b14",
      bg_surface: "#0d1424",
      bg_elevated: "#131d33",
      accent_primary: "#38bdf8",
      accent_secondary: "#8b5cf6",
    },
  },
  "studio-obsidian": {
    label: "Studio Obsidian",
    description: "Cinema-grade dark room contrast with cyan & magenta AI timeline highlights.",
    tokens: {
      bg_canvas: "#050608",
      bg_surface: "#0c0e14",
      bg_elevated: "#161923",
      accent_primary: "#06b6d4",
      accent_secondary: "#ec4899",
    },
  },
  "youtube-cobalt": {
    label: "YouTube Cobalt",
    description: "Midnight navy & electric violet analytics aesthetic.",
    tokens: {
      bg_canvas: "#060917",
      bg_surface: "#0b1227",
      bg_elevated: "#141f3f",
      accent_primary: "#22d3ee",
      accent_secondary: "#7c3aed",
    },
  },
  "aurora-graph": {
    label: "Aurora Graph",
    description: "Emerald & indigo neural graph palette for workflow orchestration.",
    tokens: {
      bg_canvas: "#040b10",
      bg_surface: "#091821",
      bg_elevated: "#102633",
      accent_primary: "#10b981",
      accent_secondary: "#6366f1",
    },
  },
};
