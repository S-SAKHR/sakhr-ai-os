"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Eye,
  FileText,
  Folder,
  FolderKanban,
  Info,
  Search,
  Tag,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { resolveStudioUrl, sakhrApi } from "@/lib/api";
import type { MediaLibraryItem } from "@/lib/types";
import { CapabilityBadge } from "@/components/CapabilityBadge";
import { useSakhrTheme } from "@/components/ThemeProvider";

export default function MediaLibraryPage() {
  const { pushToast } = useSakhrTheme();
  const [items, setItems] = useState<MediaLibraryItem[]>([]);
  const [folders, setFolders] = useState<Array<{ folder: string; item_count: number }>>([]);
  const [q, setQ] = useState("");
  const [selectedFolder, setSelectedFolder] = useState("");
  const [selectedType, setSelectedType] = useState("");
  const [uploadFolder, setUploadFolder] = useState("renders");
  const [uploadTags, setUploadTags] = useState("sci-fi,master");
  const [inspectedItem, setInspectedItem] = useState<MediaLibraryItem | null>(null);
  const [editTags, setEditTags] = useState("");
  const [editFolder, setEditFolder] = useState("");
  const [previewData, setPreviewData] = useState<{
    item: MediaLibraryItem;
    preview_url: string;
    cloud_status: string;
    storage_provider: string;
  } | null>(null);

  const loadLibrary = useCallback(async () => {
    try {
      const [list, flds] = await Promise.all([
        sakhrApi.listLibraryItems({
          q: q || undefined,
          folder: selectedFolder || undefined,
          media_type: selectedType || undefined,
        }),
        sakhrApi.listLibraryFolders(),
      ]);
      setItems(list);
      setFolders(flds);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Library Load Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  }, [q, selectedFolder, selectedType, pushToast]);

  useEffect(() => {
    loadLibrary();
  }, [loadLibrary]);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const form = new FormData();
    form.append("file", file);
    form.append("title", file.name);
    form.append("folder", uploadFolder || "general");
    form.append("tags", uploadTags);
    try {
      await sakhrApi.uploadLibraryFile(form);
      pushToast({ kind: "success", title: "Asset Uploaded", detail: file.name });
      await loadLibrary();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Upload Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleCreateNote = async () => {
    try {
      await sakhrApi.createLibraryItem({
        title: `Scene Note ${new Date().toISOString().slice(11, 19)}`,
        folder: uploadFolder || "scripts",
        tags: uploadTags.split(",").map((t) => t.trim()).filter(Boolean),
        media_type: "document",
        mime_type: "text/plain",
        inline_text: "SAKHR Studio production continuity note.",
      });
      pushToast({ kind: "success", title: "Document Created" });
      await loadLibrary();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Create Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handlePreview = async (item: MediaLibraryItem) => {
    try {
      const prev = await sakhrApi.getLibraryPreview(item.asset_id);
      setPreviewData({
        item,
        preview_url: resolveStudioUrl(prev.preview_url),
        cloud_status: prev.cloud_status,
        storage_provider: prev.storage_provider,
      });
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Preview Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleSaveMetadata = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!inspectedItem) return;
    try {
      const updated = await sakhrApi.updateLibraryItem(inspectedItem.asset_id, {
        folder: editFolder || inspectedItem.folder,
        tags: editTags
          .split(",")
          .map((t) => t.trim())
          .filter(Boolean),
      });
      setInspectedItem(updated);
      pushToast({ kind: "success", title: "Metadata Updated" });
      await loadLibrary();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Metadata Update Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleDelete = async (assetId: string) => {
    try {
      await sakhrApi.deleteLibraryItem(assetId);
      if (previewData?.item.asset_id === assetId) setPreviewData(null);
      if (inspectedItem?.asset_id === assetId) setInspectedItem(null);
      pushToast({ kind: "info", title: "Asset Deleted" });
      await loadLibrary();
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Delete Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <FolderKanban className="h-6 w-6 text-violet-400" /> Cloud Media Library
          </h1>
          <p className="text-sm text-slate-400">
            S3/Cloudflare R2 presigned asset vault with local development fallback.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            value={uploadFolder}
            onChange={(e) => setUploadFolder(e.target.value)}
            placeholder="Folder"
            className="w-28 rounded-xl border border-slate-700 bg-surface px-3 py-2 text-xs text-white"
          />
          <input
            value={uploadTags}
            onChange={(e) => setUploadTags(e.target.value)}
            placeholder="Tags (comma)"
            className="w-36 rounded-xl border border-slate-700 bg-surface px-3 py-2 text-xs text-white"
          />
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-xl bg-violet-500/25 px-3.5 py-2 text-xs font-semibold text-violet-100 hover:bg-violet-500/35">
            <Upload className="h-3.5 w-3.5" /> Upload File
            <input type="file" className="hidden" onChange={handleFileUpload} />
          </label>
          <button
            onClick={handleCreateNote}
            className="inline-flex items-center gap-1.5 rounded-xl border border-sky-500/40 bg-sky-500/15 px-3 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/25"
          >
            <FileText className="h-3.5 w-3.5" /> New Note
          </button>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        {/* Folders Sidebar */}
        <aside className="sakhr-panel space-y-2 p-4 lg:col-span-3">
          <div className="text-xs font-semibold uppercase tracking-wider text-slate-400">
            Folders
          </div>
          <button
            onClick={() => setSelectedFolder("")}
            className={`flex w-full items-center justify-between rounded-xl px-3 py-2 text-xs ${
              selectedFolder === "" ? "bg-violet-500/20 text-white" : "text-slate-400"
            }`}
          >
            <span className="flex items-center gap-2">
              <Folder className="h-3.5 w-3.5" /> All Folders
            </span>
          </button>
          {folders.map((f) => (
            <button
              key={f.folder}
              onClick={() => setSelectedFolder(f.folder)}
              className={`flex w-full items-center justify-between rounded-xl px-3 py-2 text-xs ${
                selectedFolder === f.folder ? "bg-violet-500/20 text-white" : "text-slate-400"
              }`}
            >
              <span className="flex items-center gap-2">
                <Folder className="h-3.5 w-3.5 text-cyan-400" /> {f.folder}
              </span>
              <span className="font-mono text-[10px]">{f.item_count}</span>
            </button>
          ))}

          {/* Metadata Inspector */}
          {inspectedItem && (
            <form
              onSubmit={handleSaveMetadata}
              className="mt-4 space-y-2.5 border-t border-slate-800 pt-4 text-xs"
            >
              <div className="flex items-center justify-between font-semibold text-white">
                <span className="flex items-center gap-1.5">
                  <Info className="h-3.5 w-3.5 text-sky-400" /> Metadata Inspector
                </span>
                <button
                  type="button"
                  onClick={() => setInspectedItem(null)}
                  className="text-slate-400 hover:text-white"
                >
                  <X className="h-3.5 w-3.5" />
                </button>
              </div>
              <div className="font-mono text-[10px] text-slate-400">
                ID: {inspectedItem.asset_id}
                <br />
                MIME: {inspectedItem.mime_type}
                <br />
                Key: {inspectedItem.storage_key}
              </div>
              <input
                value={editFolder}
                onChange={(e) => setEditFolder(e.target.value)}
                placeholder="Folder"
                className="w-full rounded-lg border border-slate-700 bg-canvas px-2.5 py-1.5 text-xs text-white"
              />
              <input
                value={editTags}
                onChange={(e) => setEditTags(e.target.value)}
                placeholder="Tags (comma-separated)"
                className="w-full rounded-lg border border-slate-700 bg-canvas px-2.5 py-1.5 text-xs text-white"
              />
              <button className="w-full rounded-lg bg-emerald-500/25 py-1.5 text-xs font-medium text-emerald-200">
                Save Tags & Folder
              </button>
            </form>
          )}
        </aside>

        {/* Main Grid */}
        <div className="space-y-4 lg:col-span-9">
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex flex-1 items-center gap-2 rounded-xl border border-slate-700 bg-surface px-3 py-2">
              <Search className="h-3.5 w-3.5 text-slate-400" />
              <input
                value={q}
                onChange={(e) => setQ(e.target.value)}
                placeholder="Search title or tags..."
                className="w-full bg-transparent text-xs text-white focus:outline-none"
              />
            </div>
            <select
              value={selectedType}
              onChange={(e) => setSelectedType(e.target.value)}
              className="rounded-xl border border-slate-700 bg-surface px-3 py-2 text-xs text-white"
            >
              <option value="">All Media Types</option>
              <option value="video">Video</option>
              <option value="image">Image</option>
              <option value="audio">Audio</option>
              <option value="document">Document</option>
            </select>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 xl:grid-cols-3">
            {items.map((item) => (
              <div key={item.asset_id} className="sakhr-panel flex flex-col justify-between p-4">
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="rounded bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] uppercase text-cyan-300">
                      {item.media_type}
                    </span>
                    <span className="font-mono text-[10px] text-slate-400">
                      {item.storage_provider} · {(item.size_bytes / 1024).toFixed(1)} KB
                    </span>
                  </div>
                  <div className="mt-2 truncate text-sm font-semibold text-white">{item.title}</div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {item.tags.map((t) => (
                      <span
                        key={t}
                        className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300"
                      >
                        #{t}
                      </span>
                    ))}
                  </div>
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-slate-800 pt-2.5">
                  <button
                    onClick={() => handlePreview(item)}
                    className="inline-flex items-center gap-1 text-xs text-sky-400 hover:underline"
                  >
                    <Eye className="h-3.5 w-3.5" /> Preview
                  </button>
                  <button
                    onClick={() => {
                      setInspectedItem(item);
                      setEditFolder(item.folder);
                      setEditTags(item.tags.join(", "));
                    }}
                    className="inline-flex items-center gap-1 text-xs text-slate-300 hover:text-white"
                  >
                    <Tag className="h-3.5 w-3.5" /> Inspect
                  </button>
                  <button
                    onClick={() => handleDelete(item.asset_id)}
                    className="text-rose-400 hover:text-rose-300"
                    title="Delete asset"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Media Preview Modal */}
      {previewData && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 px-4 backdrop-blur-sm"
          onClick={() => setPreviewData(null)}
        >
          <div
            className="sakhr-panel w-full max-w-2xl space-y-4 p-5 shadow-2xl"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <div>
                <div className="text-base font-semibold text-white">{previewData.item.title}</div>
                <div className="font-mono text-[11px] text-slate-400">
                  Provider: {previewData.storage_provider} · {previewData.preview_url}
                </div>
              </div>
              <div className="flex items-center gap-2">
                <CapabilityBadge status={previewData.cloud_status} compact />
                <button
                  onClick={() => setPreviewData(null)}
                  className="text-slate-400 hover:text-white"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            </div>
            {previewData.item.media_type === "image" && (
              <img
                src={previewData.preview_url}
                alt={previewData.item.title}
                className="max-h-96 w-full rounded-xl border border-slate-800 object-contain"
              />
            )}
            {previewData.item.media_type === "video" && (
              <video controls src={previewData.preview_url} className="max-h-96 w-full rounded-xl" />
            )}
            {previewData.item.media_type === "audio" && (
              <audio controls src={previewData.preview_url} className="w-full" />
            )}
            {previewData.item.media_type === "document" && (
              <iframe
                src={previewData.preview_url}
                title={previewData.item.title}
                className="h-56 w-full rounded-xl border border-slate-800 bg-canvas"
              />
            )}
          </div>
        </div>
      )}
    </div>
  );
}
