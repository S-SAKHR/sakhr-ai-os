"use client";

import React, { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import {
  ExternalLink,
  Film,
  Globe,
  Microscope,
  RefreshCw,
  Rss,
  Search,
  Tag,
} from "lucide-react";
import { sakhrApi } from "@/lib/api";
import type { ResearchItem } from "@/lib/types";
import { CapabilityBadge } from "@/components/CapabilityBadge";
import { useSakhrTheme } from "@/components/ThemeProvider";

export default function ResearchRadarPage() {
  const router = useRouter();
  const { pushToast } = useSakhrTheme();
  const [items, setItems] = useState<ResearchItem[]>([]);
  const [arxivQuery, setArxivQuery] = useState("orbital propulsion deep space");
  const [rssUrl, setRssUrl] = useState("https://www.nasa.gov/rss/dyn/breaking_news.rss");
  const [filterSource, setFilterSource] = useState<string>("");
  const [loading, setLoading] = useState(false);
  const [lastError, setLastError] = useState<string | null>(null);
  const [editingTagId, setEditingTagId] = useState<string | null>(null);
  const [tagDraft, setTagDraft] = useState("");
  const [sendingId, setSendingId] = useState<string | null>(null);

  const loadStored = useCallback(async () => {
    try {
      const list = await sakhrApi.listResearchItems(
        filterSource ? { source: filterSource } : undefined,
      );
      setItems(list);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Failed to load research items",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  }, [filterSource, pushToast]);

  useEffect(() => {
    loadStored();
  }, [loadStored]);

  const handleArxivScan = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setLastError(null);
    try {
      const res = await sakhrApi.discoverArxiv(arxivQuery, 6);
      if (res.error_detail) {
        setLastError(res.error_detail);
        pushToast({ kind: "warning", title: "arXiv Upstream Issue", detail: res.error_detail });
      } else {
        pushToast({
          kind: "success",
          title: "arXiv Discovery Complete",
          detail: `Fetched ${res.fetched_count} papers.`,
        });
      }
      await loadStored();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "arXiv Fetch Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setLoading(false);
    }
  };

  const handleRssScan = async (e: React.FormEvent) => {
    e.preventDefault();
    setLoading(true);
    setLastError(null);
    try {
      const res = await sakhrApi.discoverRss(rssUrl, 8);
      if (res.error_detail) {
        setLastError(res.error_detail);
        pushToast({ kind: "warning", title: "RSS Upstream Issue", detail: res.error_detail });
      } else {
        pushToast({
          kind: "success",
          title: "RSS Feed Synced",
          detail: `Fetched ${res.fetched_count} items.`,
        });
      }
      await loadStored();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "RSS Fetch Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setLoading(false);
    }
  };

  const handleSaveTags = async (itemId: string) => {
    const tags = tagDraft
      .split(",")
      .map((t) => t.trim())
      .filter(Boolean);
    try {
      await sakhrApi.updateResearchTags(itemId, tags);
      setEditingTagId(null);
      pushToast({ kind: "success", title: "Research Tags Saved" });
      await loadStored();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Tag Update Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleSendToStudio = async (item: ResearchItem) => {
    setSendingId(item.item_id);
    try {
      const created = await sakhrApi.sendResearchToProject(item.item_id, item.title);
      pushToast({
        kind: "success",
        title: "Created Sci-Fi Studio Project",
        detail: `${created.title} (${created.scenes} scenes)`,
      });
      router.push("/studio");
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Studio Conversion Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    } finally {
      setSendingId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <Microscope className="h-6 w-6 text-cyan-400" /> Research Intelligence Radar
          </h1>
          <p className="text-sm text-slate-400">
            Live public arXiv Atom API & RSS discovery feeding hard sci-fi narrative dossiers.
          </p>
        </div>
        <CapabilityBadge status="LIVE" />
      </div>

      {/* Fetcher Controls */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <form onSubmit={handleArxivScan} className="sakhr-panel space-y-3 p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-sky-300">
            <Search className="h-4 w-4" /> arXiv Public API Search
          </div>
          <div className="flex gap-2">
            <input
              value={arxivQuery}
              onChange={(e) => setArxivQuery(e.target.value)}
              required
              minLength={2}
              className="flex-1 rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
            />
            <button
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-sky-500/25 px-4 py-2 text-xs font-semibold text-sky-100 hover:bg-sky-500/35 disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} /> Fetch arXiv
            </button>
          </div>
        </form>

        <form onSubmit={handleRssScan} className="sakhr-panel space-y-3 p-4">
          <div className="flex items-center gap-2 text-sm font-semibold text-violet-300">
            <Rss className="h-4 w-4" /> Public RSS / Atom Feed
          </div>
          <div className="flex gap-2">
            <input
              value={rssUrl}
              onChange={(e) => setRssUrl(e.target.value)}
              required
              type="url"
              className="flex-1 rounded-xl border border-slate-700 bg-canvas px-3 py-2 text-xs text-white"
            />
            <button
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-violet-500/25 px-4 py-2 text-xs font-semibold text-violet-100 hover:bg-violet-500/35 disabled:opacity-50"
            >
              <Globe className="h-3.5 w-3.5" /> Fetch RSS
            </button>
          </div>
        </form>
      </div>

      {lastError && (
        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-200">
          Upstream note: {lastError}
        </div>
      )}

      {/* Filter Tabs */}
      <div className="flex items-center gap-2">
        {[
          { label: "All Sources", val: "" },
          { label: "arXiv", val: "arxiv" },
          { label: "RSS Feeds", val: "rss" },
        ].map((f) => (
          <button
            key={f.label}
            onClick={() => setFilterSource(f.val)}
            className={`rounded-lg border px-3 py-1.5 text-xs ${
              filterSource === f.val
                ? "border-sky-400 bg-sky-500/20 text-white"
                : "border-slate-700 text-slate-400"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* Results */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {items.length === 0 ? (
          <div className="sakhr-panel col-span-full p-6 text-center text-sm text-slate-400">
            No cached research items yet. Run an arXiv or RSS query above.
          </div>
        ) : (
          items.map((item) => (
            <article key={item.item_id} className="sakhr-panel flex flex-col justify-between p-4">
              <div>
                <div className="flex items-center justify-between gap-2">
                  <span className="rounded bg-sky-500/15 px-2 py-0.5 font-mono text-[10px] uppercase text-sky-300">
                    {item.source}
                  </span>
                  {item.published_at && (
                    <span className="font-mono text-[10px] text-slate-500">
                      {item.published_at.slice(0, 10)}
                    </span>
                  )}
                </div>
                <h3 className="mt-2 text-sm font-semibold text-white">{item.title}</h3>
                {item.authors.length > 0 && (
                  <div className="mt-1 text-[11px] text-cyan-300/80">
                    {item.authors.slice(0, 3).join(", ")}
                  </div>
                )}
                <p className="mt-2 line-clamp-3 text-xs text-slate-400">{item.summary}</p>
              </div>

              <div className="mt-4 space-y-2.5 border-t border-slate-800 pt-3">
                {editingTagId === item.item_id ? (
                  <div className="flex gap-2">
                    <input
                      value={tagDraft}
                      onChange={(e) => setTagDraft(e.target.value)}
                      placeholder="comma-separated tags"
                      className="flex-1 rounded-lg border border-slate-700 bg-canvas px-2 py-1 text-xs text-white"
                    />
                    <button
                      onClick={() => handleSaveTags(item.item_id)}
                      className="rounded-lg bg-emerald-500/25 px-2.5 py-1 text-xs text-emerald-200"
                    >
                      Save
                    </button>
                  </div>
                ) : (
                  <div className="flex flex-wrap items-center gap-1">
                    {item.tags.slice(0, 4).map((t) => (
                      <span
                        key={t}
                        className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                      >
                        {t}
                      </span>
                    ))}
                    <button
                      onClick={() => {
                        setEditingTagId(item.item_id);
                        setTagDraft(item.tags.join(", "));
                      }}
                      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-slate-400 hover:text-white"
                    >
                      <Tag className="h-3 w-3" /> Edit Tags
                    </button>
                  </div>
                )}

                <div className="flex items-center justify-between gap-2">
                  <button
                    disabled={sendingId === item.item_id}
                    onClick={() => handleSendToStudio(item)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-violet-500/25 px-2.5 py-1.5 text-xs font-medium text-violet-200 hover:bg-violet-500/35 disabled:opacity-50"
                  >
                    <Film className="h-3.5 w-3.5" />
                    {sendingId === item.item_id ? "Creating..." : "Send to Sci-Fi Studio Project"}
                  </button>
                  <a
                    href={item.url}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 text-xs text-sky-400 hover:underline"
                  >
                    Source <ExternalLink className="h-3 w-3" />
                  </a>
                </div>
              </div>
            </article>
          ))
        )}
      </div>
    </div>
  );
}
