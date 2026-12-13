import type { Config } from "tailwindcss";

const config: Config = {
  content: [
    "./src/pages/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/components/**/*.{js,ts,jsx,tsx,mdx}",
    "./src/app/**/*.{js,ts,jsx,tsx,mdx}",
  ],
  theme: {
    extend: {
      colors: {
        canvas: "var(--sakhr-bg-canvas)",
        surface: "var(--sakhr-bg-surface)",
        elevated: "var(--sakhr-bg-elevated)",
        primary: "var(--sakhr-accent-primary)",
        secondary: "var(--sakhr-accent-secondary)",
        emeraldGlow: "var(--sakhr-accent-emerald)",
        amberGlow: "var(--sakhr-accent-amber)",
        magentaGlow: "var(--sakhr-accent-magenta)",
      },
      borderRadius: {
        sakhr: "var(--sakhr-radius)",
      },
      fontFamily: {
        sans: ["var(--font-inter)", "system-ui", "sans-serif"],
        mono: ["var(--font-mono)", "ui-monospace", "monospace"],
      },
    },
  },
  plugins: [],
};
export default config;
