"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Bot,
  CheckCircle2,
  Cpu,
  GitBranch,
  Play,
  Plus,
  Radio,
  RotateCcw,
  Save,
  ShieldAlert,
  Trash2,
  Workflow,
  XCircle,
} from "lucide-react";
import { sakhrApi } from "@/lib/api";
import type {
  ModelEntry,
  WorkflowDefinition,
  WorkflowEdge,
  WorkflowNode,
  WorkflowRunEvent,
  WorkflowRunRecord,
  WorkflowStepLog,
} from "@/lib/types";
import { CapabilityBadge } from "@/components/CapabilityBadge";
import { useSakhrTheme } from "@/components/ThemeProvider";

const NODE_PALETTE = [
  { group: "Trigger", type: "trigger", label: "Idea Approved", color: "border-sky-400 bg-sky-500/15 text-sky-200" },
  { group: "Agent", type: "research_arxiv", label: "Research Radar", color: "border-cyan-400 bg-cyan-500/15 text-cyan-200" },
  { group: "Agent", type: "screenplay", label: "Screenplay Writer", color: "border-emerald-400 bg-emerald-500/15 text-emerald-200" },
  { group: "Agent", type: "characters", label: "Character Continuity", color: "border-teal-400 bg-teal-500/15 text-teal-200" },
  { group: "Agent", type: "scenes", label: "Scene Breakdown", color: "border-indigo-400 bg-indigo-500/15 text-indigo-200" },
  { group: "Tool", type: "visual_audio_prep", label: "Visual/Audio Prep", color: "border-blue-400 bg-blue-500/15 text-blue-200" },
  { group: "Approval", type: "approval_gate", label: "Human Approval Gate", color: "border-amber-400 bg-amber-500/15 text-amber-200" },
  { group: "Action", type: "youtube_stage", label: "YouTube Stage", color: "border-violet-400 bg-violet-500/15 text-violet-200" },
  { group: "Action", type: "analytics", label: "Analytics Hook", color: "border-purple-400 bg-purple-500/15 text-purple-200" },
  { group: "Action", type: "gpu_video_render", label: "GPU Video Render", color: "border-fuchsia-400 bg-fuchsia-500/15 text-fuchsia-200" },
];

function nodeStyle(type: string) {
  return (
    NODE_PALETTE.find((n) => n.type === type)?.color ||
    "border-slate-500 bg-slate-800/70 text-slate-200"
  );
}

function statusPillClass(status: string) {
  if (status === "COMPLETED") return "bg-emerald-500/25 text-emerald-300";
  if (status === "AWAITING_APPROVAL") return "bg-amber-500/25 text-amber-300";
  if (status === "FAILED" || status === "REJECTED") return "bg-rose-500/25 text-rose-300";
  if (status === "BLOCKED") return "bg-fuchsia-500/25 text-fuchsia-300";
  return "bg-slate-700/60 text-slate-300";
}

export default function AgentsWorkflowStudioPage() {
  const { pushToast } = useSakhrTheme();
  const [models, setModels] = useState<ModelEntry[]>([]);
  const [workflows, setWorkflows] = useState<WorkflowDefinition[]>([]);
  const [activeWf, setActiveWf] = useState<WorkflowDefinition | null>(null);
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const [connectTargetId, setConnectTargetId] = useState<string>("");
  const [nodes, setNodes] = useState<WorkflowNode[]>([]);
  const [edges, setEdges] = useState<WorkflowEdge[]>([]);
  const [wfName, setWfName] = useState("SAKHR Production Pipeline");
  const [activeRun, setActiveRun] = useState<WorkflowRunRecord | null>(null);
  const [sseEvents, setSseEvents] = useState<WorkflowRunEvent[]>([]);
  const [stepLogs, setStepLogs] = useState<WorkflowStepLog[]>([]);
  const [running, setRunning] = useState(false);

  const loadWorkspace = useCallback(async () => {
    try {
      const [summary, wfList] = await Promise.all([
        sakhrApi.getStudioSummary(),
        sakhrApi.listWorkflows(),
      ]);
      setModels(summary.models);
      setWorkflows(wfList);
      if (wfList.length > 0 && !activeWf) {
        const first = wfList[0];
        setActiveWf(first);
        setWfName(first.name);
        setNodes(first.nodes);
        setEdges(first.edges);
        setSelectedNodeId(first.nodes[0]?.id || null);
      }
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Failed to load Agents Studio",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  }, [activeWf, pushToast]);

  useEffect(() => {
    loadWorkspace();
  }, [loadWorkspace]);

  const refreshRunLogs = async (runId: string) => {
    try {
      const logs = await sakhrApi.listWorkflowRunLogs(runId);
      setStepLogs(logs);
    } catch {
      // Ignore if run logs unavailable
    }
  };

  const streamRunEvents = (run: WorkflowRunRecord) => {
    setActiveRun(run);
    setSseEvents([]);
    const es = new EventSource(sakhrApi.workflowRunEventsUrl(run.run_id));
    es.addEventListener("step", (ev) => {
      const parsed = JSON.parse((ev as MessageEvent).data) as WorkflowRunEvent;
      setSseEvents((prev) => [...prev, parsed]);
    });
    es.addEventListener("done", () => {
      es.close();
      setRunning(false);
      refreshRunLogs(run.run_id);
    });
    es.onerror = () => {
      es.close();
      setSseEvents(run.events);
      setRunning(false);
      refreshRunLogs(run.run_id);
    };
  };

  const addNodeFromPalette = (tpl: (typeof NODE_PALETTE)[number]) => {
    const id = `node_${Date.now().toString(36)}`;
    const x = 40 + (nodes.length % 4) * 240;
    const y = 60 + Math.floor(nodes.length / 4) * 150;
    const newNode: WorkflowNode = {
      id,
      type: tpl.type,
      label: tpl.label,
      position: { x, y },
      config: {
        system_prompt: `Execute ${tpl.label} stage cleanly.`,
        model_id: "sakhr-deterministic-mock-v1",
        tool_permissions: [tpl.type],
      },
    };
    const nextNodes = [...nodes, newNode];
    const nextEdges =
      nodes.length > 0
        ? [
            ...edges,
            {
              id: `e_${Date.now().toString(36)}`,
              source: nodes[nodes.length - 1].id,
              target: id,
            },
          ]
        : edges;
    setNodes(nextNodes);
    setEdges(nextEdges);
    setSelectedNodeId(id);
  };

  const handleSaveWorkflow = async () => {
    try {
      let saved: WorkflowDefinition;
      if (activeWf) {
        saved = await sakhrApi.updateWorkflow(activeWf.workflow_id, {
          name: wfName,
          nodes,
          edges,
        });
      } else {
        saved = await sakhrApi.createWorkflow({
          name: wfName,
          description: "Visual DAG created in SAKHR Agents IDE",
          nodes,
          edges,
        });
      }
      setActiveWf(saved);
      pushToast({ kind: "success", title: "Workflow Saved", detail: saved.workflow_id });
      const list = await sakhrApi.listWorkflows();
      setWorkflows(list);
    } catch (err) {
      pushToast({
        kind: "error",
        title: "Workflow Save Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleRunWorkflow = async () => {
    setRunning(true);
    try {
      let targetWf = activeWf;
      if (!targetWf) {
        targetWf = await sakhrApi.createWorkflow({
          name: wfName,
          description: "Visual DAG created in SAKHR Agents IDE",
          nodes,
          edges,
        });
        setActiveWf(targetWf);
      } else {
        targetWf = await sakhrApi.updateWorkflow(targetWf.workflow_id, {
          name: wfName,
          nodes,
          edges,
        });
      }
      const run = await sakhrApi.runWorkflow(targetWf.workflow_id);
      streamRunEvents(run);
    } catch (err) {
      setRunning(false);
      pushToast({
        kind: "error",
        title: "Workflow Execution Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleApproveStep = async (approved: boolean) => {
    if (!activeRun || !activeRun.pending_node_id) return;
    setRunning(true);
    try {
      const updated = await sakhrApi.approveWorkflowStep(
        activeRun.run_id,
        activeRun.pending_node_id,
        {
          approved,
          reviewer: "workflow_director",
          notes: approved ? "Approved in Visual IDE" : "Rejected in Visual IDE",
        },
      );
      pushToast({
        kind: approved ? "success" : "warning",
        title: approved ? "Approval Gate Cleared" : "Step Rejected",
        detail: `Run status: ${updated.status}`,
      });
      streamRunEvents(updated);
    } catch (err) {
      setRunning(false);
      pushToast({
        kind: "error",
        title: "Approval Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleRetrySelectedStep = async () => {
    if (!activeRun || !selectedNodeId) return;
    setRunning(true);
    try {
      const updated = await sakhrApi.retryWorkflowStep(activeRun.run_id, selectedNodeId);
      pushToast({ kind: "info", title: "Step Retried", detail: `Run status: ${updated.status}` });
      streamRunEvents(updated);
    } catch (err) {
      setRunning(false);
      pushToast({
        kind: "error",
        title: "Retry Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const handleResumeRun = async () => {
    if (!activeRun) return;
    setRunning(true);
    try {
      const updated = await sakhrApi.resumeWorkflowRun(activeRun.run_id);
      pushToast({ kind: "info", title: "Run Resumed", detail: `Status: ${updated.status}` });
      streamRunEvents(updated);
    } catch (err) {
      setRunning(false);
      pushToast({
        kind: "error",
        title: "Resume Failed",
        detail: err instanceof Error ? err.message : "Error",
      });
    }
  };

  const selectedNode = nodes.find((n) => n.id === selectedNodeId) || null;
  const selectedNodeState =
    (selectedNode && activeRun?.node_states?.[selectedNode.id]) || "IDLE";

  const updateSelectedConfig = (patch: Record<string, unknown>) => {
    if (!selectedNode) return;
    setNodes((prev) =>
      prev.map((n) =>
        n.id === selectedNode.id ? { ...n, config: { ...n.config, ...patch } } : n,
      ),
    );
  };

  const handleConnectEdge = () => {
    if (!selectedNode || !connectTargetId || selectedNode.id === connectTargetId) return;
    const exists = edges.some(
      (e) => e.source === selectedNode.id && e.target === connectTargetId,
    );
    if (!exists) {
      setEdges((prev) => [
        ...prev,
        {
          id: `e_${Date.now().toString(36)}`,
          source: selectedNode.id,
          target: connectTargetId,
        },
      ]);
    }
    setConnectTargetId("");
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="flex items-center gap-2 text-2xl font-bold text-white">
            <Bot className="h-6 w-6 text-sky-400" /> AI Agent Hub & Resumable Workflow IDE
          </h1>
          <p className="text-sm text-slate-400">
            3-pane DAG orchestrator with human approval pauses, step retries, and durable step logs.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            value={activeWf?.workflow_id || ""}
            onChange={(e) => {
              const found = workflows.find((w) => w.workflow_id === e.target.value);
              if (found) {
                setActiveWf(found);
                setWfName(found.name);
                setNodes(found.nodes);
                setEdges(found.edges);
                setSelectedNodeId(found.nodes[0]?.id || null);
              }
            }}
            className="rounded-xl border border-slate-700 bg-surface px-3 py-2 text-xs text-white"
          >
            <option value="">New Draft Graph</option>
            {workflows.map((w) => (
              <option key={w.workflow_id} value={w.workflow_id}>
                {w.name}
              </option>
            ))}
          </select>
          <input
            value={wfName}
            onChange={(e) => setWfName(e.target.value)}
            className="rounded-xl border border-slate-700 bg-surface px-3 py-2 text-xs text-white"
          />
          <button
            onClick={handleSaveWorkflow}
            className="inline-flex items-center gap-1.5 rounded-xl border border-sky-500/40 bg-sky-500/15 px-3 py-2 text-xs font-medium text-sky-200 hover:bg-sky-500/25"
          >
            <Save className="h-3.5 w-3.5" /> Save DAG
          </button>
          <button
            disabled={running || nodes.length === 0}
            onClick={handleRunWorkflow}
            className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-500/25 px-3.5 py-2 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/35 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" /> {running ? "Running..." : "Run & Stream SSE"}
          </button>
        </div>
      </div>

      {/* Approval / Resume Banner when Run is Paused or Blocked */}
      {activeRun && (
        <div className="sakhr-panel flex flex-wrap items-center justify-between gap-3 px-4 py-3">
          <div className="flex items-center gap-2 text-xs">
            <ShieldAlert className="h-4 w-4 text-amber-400" />
            <span className="font-mono text-slate-300">Run {activeRun.run_id}:</span>
            <span className={`rounded-full px-2.5 py-0.5 font-mono text-[10px] ${statusPillClass(activeRun.status)}`}>
              {activeRun.status}
            </span>
            {activeRun.pending_node_id && (
              <span className="text-amber-200">
                Paused at node <code>{activeRun.pending_node_id}</code>
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {activeRun.status === "AWAITING_APPROVAL" && (
              <>
                <button
                  onClick={() => handleApproveStep(true)}
                  className="inline-flex items-center gap-1 rounded-lg bg-emerald-500/25 px-3 py-1.5 text-xs font-medium text-emerald-200"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" /> Approve & Resume
                </button>
                <button
                  onClick={() => handleApproveStep(false)}
                  className="inline-flex items-center gap-1 rounded-lg bg-rose-500/25 px-3 py-1.5 text-xs font-medium text-rose-200"
                >
                  <XCircle className="h-3.5 w-3.5" /> Reject
                </button>
              </>
            )}
            {selectedNode &&
              ["FAILED", "BLOCKED", "REJECTED"].includes(selectedNodeState) && (
                <button
                  onClick={handleRetrySelectedStep}
                  className="inline-flex items-center gap-1 rounded-lg bg-amber-500/25 px-3 py-1.5 text-xs font-medium text-amber-200"
                >
                  <RotateCcw className="h-3.5 w-3.5" /> Retry Step
                </button>
              )}
            {activeRun.status !== "AWAITING_APPROVAL" && activeRun.status !== "COMPLETED" && (
              <button
                onClick={handleResumeRun}
                className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 bg-sky-500/15 px-3 py-1.5 text-xs text-sky-200"
              >
                <Play className="h-3.5 w-3.5" /> Resume
              </button>
            )}
          </div>
        </div>
      )}

      {/* 3-Pane Visual Workflow IDE */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Left: Typed Node Palette */}
        <section className="sakhr-panel space-y-2 p-4 lg:col-span-3">
          <h2 className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <Workflow className="h-4 w-4 text-sky-400" /> Node Palette
          </h2>
          <div className="max-h-[430px] space-y-2 overflow-y-auto pr-1">
            {NODE_PALETTE.map((tpl) => (
              <button
                key={`${tpl.type}-${tpl.label}`}
                onClick={() => addNodeFromPalette(tpl)}
                className={`flex w-full items-center justify-between rounded-xl border px-3 py-2 text-left text-xs font-medium transition hover:scale-[1.01] ${tpl.color}`}
              >
                <div>
                  <div className="font-mono text-[9px] uppercase opacity-75">{tpl.group}</div>
                  <div>{tpl.label}</div>
                </div>
                <Plus className="h-3.5 w-3.5" />
              </button>
            ))}
          </div>
        </section>

        {/* Center: Interactive DAG Canvas */}
        <section className="sakhr-panel relative min-h-[460px] overflow-auto p-4 lg:col-span-5">
          <div className="mb-3 flex items-center justify-between text-xs text-slate-400">
            <span>DAG Canvas ({nodes.length} nodes · {edges.length} edges)</span>
            <button
              onClick={() => {
                setActiveWf(null);
                setNodes([]);
                setEdges([]);
                setActiveRun(null);
              }}
              className="text-rose-300 hover:underline"
            >
              Clear Canvas
            </button>
          </div>

          <div className="relative min-h-[440px] min-w-[920px] rounded-xl border border-slate-800/90 bg-canvas/70 p-4">
            <svg className="pointer-events-none absolute inset-0 h-full w-full">
              {edges.map((edge) => {
                const src = nodes.find((n) => n.id === edge.source);
                const dst = nodes.find((n) => n.id === edge.target);
                if (!src || !dst) return null;
                const x1 = src.position.x + 190;
                const y1 = src.position.y + 34;
                const x2 = dst.position.x;
                const y2 = dst.position.y + 34;
                return (
                  <path
                    key={edge.id}
                    d={`M ${x1} ${y1} C ${(x1 + x2) / 2} ${y1}, ${(x1 + x2) / 2} ${y2}, ${x2} ${y2}`}
                    stroke="#38bdf8"
                    strokeWidth="2"
                    fill="none"
                    strokeOpacity="0.55"
                  />
                );
              })}
            </svg>

            {nodes.map((node) => {
              const st = activeRun?.node_states?.[node.id] || "IDLE";
              return (
                <div
                  key={node.id}
                  onClick={() => setSelectedNodeId(node.id)}
                  style={{ left: `${node.position.x}px`, top: `${node.position.y}px` }}
                  className={`absolute w-48 cursor-pointer rounded-xl border p-3 shadow-lg backdrop-blur-md transition ${nodeStyle(
                    node.type,
                  )} ${selectedNodeId === node.id ? "ring-2 ring-white/80" : ""}`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-mono text-[9px] uppercase opacity-75">{node.type}</span>
                    {st !== "IDLE" && (
                      <span className={`rounded px-1.5 py-0.5 font-mono text-[9px] ${statusPillClass(st)}`}>
                        {st}
                      </span>
                    )}
                  </div>
                  <div className="mt-1 truncate text-xs font-semibold">{node.label}</div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Right: Node Inspector & Durable Step Logs */}
        <section className="sakhr-panel space-y-4 p-4 lg:col-span-4">
          <div>
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-300">
              Node Inspector
            </h2>
            {selectedNode ? (
              <div className="mt-3 space-y-2.5 text-xs">
                <input
                  value={selectedNode.label}
                  onChange={(e) =>
                    setNodes((prev) =>
                      prev.map((n) =>
                        n.id === selectedNode.id ? { ...n, label: e.target.value } : n,
                      ),
                    )
                  }
                  placeholder="Node Label"
                  className="w-full rounded-lg border border-slate-700 bg-canvas px-2.5 py-1.5 text-white"
                />

                <textarea
                  rows={2}
                  value={String(selectedNode.config.system_prompt ?? "")}
                  onChange={(e) => updateSelectedConfig({ system_prompt: e.target.value })}
                  placeholder="System Prompt"
                  className="w-full rounded-lg border border-slate-700 bg-canvas p-2 text-slate-200"
                />

                <select
                  value={String(selectedNode.config.model_id ?? "sakhr-deterministic-mock-v1")}
                  onChange={(e) => updateSelectedConfig({ model_id: e.target.value })}
                  className="w-full rounded-lg border border-slate-700 bg-canvas px-2.5 py-1.5 text-white"
                >
                  <option value="sakhr-deterministic-mock-v1">sakhr-deterministic-mock-v1 (DEV_MOCK)</option>
                  {models.map((m) => (
                    <option key={m.model_id} value={m.model_id}>
                      {m.model_id} ({m.provider})
                    </option>
                  ))}
                </select>

                <input
                  value={
                    Array.isArray(selectedNode.config.tool_permissions)
                      ? (selectedNode.config.tool_permissions as string[]).join(", ")
                      : ""
                  }
                  onChange={(e) =>
                    updateSelectedConfig({
                      tool_permissions: e.target.value
                        .split(",")
                        .map((s) => s.trim())
                        .filter(Boolean),
                    })
                  }
                  placeholder="Tool permissions (comma-separated)"
                  className="w-full rounded-lg border border-slate-700 bg-canvas px-2.5 py-1.5 font-mono text-[11px] text-slate-200"
                />

                {/* Edge Connector */}
                <div className="flex items-center gap-1.5">
                  <select
                    value={connectTargetId}
                    onChange={(e) => setConnectTargetId(e.target.value)}
                    className="flex-1 rounded-lg border border-slate-700 bg-canvas px-2 py-1.5 text-[11px] text-white"
                  >
                    <option value="">Connect edge to...</option>
                    {nodes
                      .filter((n) => n.id !== selectedNode.id)
                      .map((n) => (
                        <option key={n.id} value={n.id}>
                          {n.label}
                        </option>
                      ))}
                  </select>
                  <button
                    type="button"
                    onClick={handleConnectEdge}
                    className="inline-flex items-center gap-1 rounded-lg border border-sky-500/40 px-2.5 py-1.5 text-[11px] text-sky-200"
                  >
                    <GitBranch className="h-3 w-3" /> Link
                  </button>
                </div>

                <div className="flex items-center justify-between pt-1">
                  <button
                    type="button"
                    onClick={() => {
                      setNodes((prev) => prev.filter((n) => n.id !== selectedNode.id));
                      setEdges((prev) =>
                        prev.filter(
                          (e) => e.source !== selectedNode.id && e.target !== selectedNode.id,
                        ),
                      );
                      setSelectedNodeId(null);
                    }}
                    className="inline-flex items-center gap-1 text-rose-300 hover:underline"
                  >
                    <Trash2 className="h-3.5 w-3.5" /> Remove Node
                  </button>
                  <span className="font-mono text-[10px] text-slate-400">
                    State: {selectedNodeState}
                  </span>
                </div>
              </div>
            ) : (
              <div className="mt-2 text-xs text-slate-500">Select a node on the canvas.</div>
            )}
          </div>

          {/* SSE & Persisted Step Logs */}
          <div className="border-t border-slate-800 pt-3">
            <div className="mb-2 flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-semibold text-emerald-300">
                <Radio className="h-3.5 w-3.5" /> Execution & Step Logs
              </span>
              <span className="font-mono text-[10px] text-slate-400">
                {stepLogs.length > 0 ? `${stepLogs.length} persisted logs` : `${sseEvents.length} events`}
              </span>
            </div>
            <div className="max-h-52 space-y-2 overflow-y-auto">
              {(stepLogs.length > 0 ? stepLogs : sseEvents).map((ev, idx) => (
                <div key={idx} className="sakhr-elevated p-2.5 text-xs">
                  <div className="flex items-center justify-between gap-1">
                    <span className="font-semibold text-white">{ev.node_label}</span>
                    <CapabilityBadge status={ev.capability_status} compact />
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[11px] text-slate-400">
                    <span>{ev.message}</span>
                    <span className="font-mono text-[9px]">{ev.status}</span>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>

      {/* Model Registry Hub */}
      <section className="sakhr-panel p-5">
        <h2 className="mb-3 flex items-center gap-2 text-base font-semibold text-white">
          <Cpu className="h-4 w-4 text-violet-400" /> Registered AI Models & Compute Gates
        </h2>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
          {models.map((m) => (
            <div key={m.model_id} className="sakhr-elevated p-3.5">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-white">{m.display_name}</span>
                <CapabilityBadge
                  status={
                    m.local_capable
                      ? "LIVE"
                      : m.requires_gpu_worker
                        ? "EXTERNAL_GPU_REQUIRED"
                        : "CREDENTIALS_REQUIRED"
                  }
                  compact
                />
              </div>
              <div className="mt-1 font-mono text-[10px] text-slate-400">
                {m.model_id} · {m.modality} · {m.license} · {m.vram_required_gb}GB VRAM
              </div>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
