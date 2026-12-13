import React from "react";
import type { CapabilityStatus } from "@/lib/types";

export function CapabilityBadge({
  status,
  compact = false,
}: {
  status: CapabilityStatus | string;
  compact?: boolean;
}) {
  const norm = String(status).toUpperCase();
  const styles =
    norm === "LIVE"
      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
      : norm === "EXTERNAL_GPU_REQUIRED"
        ? "border-fuchsia-500/40 bg-fuchsia-500/15 text-fuchsia-300"
        : norm === "DEV_MOCK"
          ? "border-slate-500/40 bg-slate-500/15 text-slate-300"
          : "border-amber-500/40 bg-amber-500/15 text-amber-300";

  const dot =
    norm === "LIVE"
      ? "bg-emerald-400"
      : norm === "EXTERNAL_GPU_REQUIRED"
        ? "bg-fuchsia-400"
        : norm === "DEV_MOCK"
          ? "bg-slate-400"
          : "bg-amber-400";

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border font-mono uppercase tracking-wider ${
        compact ? "px-2 py-0.5 text-[10px]" : "px-2.5 py-1 text-[11px]"
      } ${styles}`}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
      {norm}
    </span>
  );
}
