import type {
  AuthBootstrapResponse,
  DesignProfile,
  DesignTokens,
  MediaLibraryItem,
  OperatorPrincipal,
  ProviderHealthResult,
  ResearchDiscoverResponse,
  ResearchItem,
  StudioBundleStatus,
  StudioConsoleSummary,
  SystemCapabilitiesResponse,
  WorkflowDefinition,
  WorkflowEdge,
  WorkflowNode,
  WorkflowRunRecord,
  WorkflowStepLog,
  YouTubeConsoleOverview,
} from "./types";

export const STUDIO_API_BASE =
  process.env.NEXT_PUBLIC_STUDIO_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8001";

export const YOUTUBE_API_BASE =
  process.env.NEXT_PUBLIC_YOUTUBE_API_URL?.replace(/\/$/, "") || "http://127.0.0.1:8002";

const TOKEN_STORAGE_KEY = "sakhr_operator_jwt";

export function getStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return window.localStorage.getItem(TOKEN_STORAGE_KEY);
}

export function setStoredToken(token: string | null): void {
  if (typeof window === "undefined") return;
  if (token) {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
  } else {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
  }
}

export class ApiClientError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<T>(
  baseUrl: string,
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const token = getStoredToken();
  const headers = new Headers(init.headers);
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }
  if (!(init.body instanceof FormData) && !headers.has("Content-Type") && init.body) {
    headers.set("Content-Type", "application/json");
  }

  const res = await fetch(`${baseUrl}${path}`, {
    ...init,
    headers,
    cache: "no-store",
  });

  if (!res.ok) {
    let detail = `HTTP ${res.status}`;
    try {
      const errBody = await res.json();
      detail = errBody.detail || JSON.stringify(errBody);
    } catch {
      detail = await res.text().catch(() => detail);
    }
    throw new ApiClientError(res.status, detail);
  }
  return (await res.json()) as T;
}

export function studioAssetContentUrl(assetId: string): string {
  return `${STUDIO_API_BASE}/api/v1/assets/${encodeURIComponent(assetId)}/content`;
}

export function resolveStudioUrl(pathOrUrl: string): string {
  if (pathOrUrl.startsWith("http://") || pathOrUrl.startsWith("https://")) {
    return pathOrUrl;
  }
  return `${STUDIO_API_BASE}${pathOrUrl.startsWith("/") ? "" : "/"}${pathOrUrl}`;
}

export const sakhrApi = {
  // System & Auth
  getStudioCapabilities: () =>
    requestJson<SystemCapabilitiesResponse>(STUDIO_API_BASE, "/api/v1/system/capabilities"),
  getYoutubeCapabilities: () =>
    requestJson<SystemCapabilitiesResponse>(YOUTUBE_API_BASE, "/api/v1/system/capabilities"),

  bootstrapOperatorToken: async (operatorId: string, bootstrapSecret?: string) => {
    const headers: Record<string, string> = {};
    if (bootstrapSecret) {
      headers["X-Bootstrap-Secret"] = bootstrapSecret;
    }
    const res = await requestJson<AuthBootstrapResponse>(STUDIO_API_BASE, "/api/v1/auth/bootstrap", {
      method: "POST",
      headers,
      body: JSON.stringify({
        operator_id: operatorId,
        role: "operator",
        bootstrap_secret: bootstrapSecret || null,
      }),
    });
    setStoredToken(res.access_token);
    return res;
  },

  loginOperator: async (username: string, password: string) => {
    const res = await requestJson<AuthBootstrapResponse>(STUDIO_API_BASE, "/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password }),
    });
    setStoredToken(res.access_token);
    return res;
  },

  getAuthMe: () => requestJson<OperatorPrincipal>(STUDIO_API_BASE, "/api/v1/auth/me"),

  listProviders: () =>
    requestJson<ProviderHealthResult[]>(STUDIO_API_BASE, "/api/v1/system/providers"),

  testProviderHealth: (providerId: string, probeRemote = true) =>
    requestJson<ProviderHealthResult>(
      STUDIO_API_BASE,
      `/api/v1/system/providers/${encodeURIComponent(providerId)}/health?probe_remote=${probeRemote}`,
      { method: "POST" },
    ),

  // Studio Summary, Blueprints, Bundles, Approvals
  getStudioSummary: () =>
    requestJson<StudioConsoleSummary>(STUDIO_API_BASE, "/api/v1/console/summary"),

  generateBlueprint: (payload: {
    project_title: string;
    prompt: string;
    target_format: string;
    target_duration_seconds: number;
  }) =>
    requestJson<{ output_path: string; scene_database: Record<string, unknown> }>(
      STUDIO_API_BASE,
      "/api/v1/creative/blueprints",
      { method: "POST", body: JSON.stringify(payload) },
    ),

  submitProductionBundle: (payload: {
    idempotency_key: string;
    project_title: string;
    prompt: string;
    target_format: string;
    target_duration_seconds: number;
    commercial_required: boolean;
    require_human_approval: boolean;
  }) =>
    requestJson<StudioBundleStatus>(STUDIO_API_BASE, "/api/v1/production/bundles", {
      method: "POST",
      headers: { "Idempotency-Key": payload.idempotency_key },
      body: JSON.stringify(payload),
    }),

  decideStudioApproval: (
    approvePath: string,
    decision: { approved: boolean; reviewer: string; decision_notes: string },
  ) =>
    requestJson<Record<string, unknown>>(STUDIO_API_BASE, approvePath, {
      method: "POST",
      body: JSON.stringify(decision),
    }),

  exportWorkerPacket: (bundleJobId: string) =>
    requestJson<{ output_path: string; packet: Record<string, unknown> }>(
      STUDIO_API_BASE,
      `/api/v1/production/bundles/${encodeURIComponent(bundleJobId)}/worker-packet`,
      { method: "POST" },
    ),

  updateSceneInline: (
    projectId: string,
    sceneId: string,
    payload: { title?: string; summary?: string; dramatic_beat?: string; screenplay_text?: string },
  ) =>
    requestJson<Record<string, unknown>>(
      STUDIO_API_BASE,
      `/api/v1/creative/projects/${encodeURIComponent(projectId)}/scenes/${encodeURIComponent(sceneId)}`,
      { method: "PUT", body: JSON.stringify(payload) },
    ),

  reorderSceneShots: (projectId: string, sceneId: string, shotIds: string[]) =>
    requestJson<Record<string, unknown>>(
      STUDIO_API_BASE,
      `/api/v1/creative/projects/${encodeURIComponent(projectId)}/scenes/${encodeURIComponent(sceneId)}/shots/reorder`,
      { method: "PUT", body: JSON.stringify({ shot_ids: shotIds }) },
    ),

  // YouTube Manager
  getYoutubeOverview: (channelId?: string) =>
    requestJson<YouTubeConsoleOverview>(
      YOUTUBE_API_BASE,
      channelId ? `/api/v1/console/overview?channel_id=${encodeURIComponent(channelId)}` : "/api/v1/console/overview",
    ),

  connectSandboxChannel: async (title: string, handle: string) => {
    const start = await requestJson<{ authorization_url: string; state: string }>(
      YOUTUBE_API_BASE,
      "/api/v1/youtube/channels/connect/start",
      { method: "POST", body: JSON.stringify({ channel_hint: handle }) },
    );
    const channelId = `UC_${handle.replace(/[^A-Za-z0-9]/g, "").slice(0, 12) || "SAKHR"}_${Date.now().toString(36)}`;
    return requestJson<Record<string, unknown>>(
      YOUTUBE_API_BASE,
      "/api/v1/youtube/channels/connect/callback",
      {
        method: "POST",
        body: JSON.stringify({
          code: `sandbox_code_${Date.now()}`,
          state: start.state,
          channel_id: channelId,
          channel_title: title,
          handle,
          live_publish_allowed: false,
        }),
      },
    );
  },

  generateYoutubeStrategy: (payload: {
    seed_domain: string;
    target_format: string;
    target_duration_seconds: number;
  }) =>
    requestJson<Record<string, unknown>>(YOUTUBE_API_BASE, "/api/v1/strategy/generate", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  produceAndStageForChannel: (
    channelId: string,
    payload: {
      strategy_id?: string;
      manual_title?: string;
      manual_prompt?: string;
      target_format?: string;
      target_duration_seconds?: number;
      desired_privacy?: string;
      reviewer?: string;
    },
  ) =>
    requestJson<Record<string, unknown>>(
      YOUTUBE_API_BASE,
      `/api/v1/console/channels/${encodeURIComponent(channelId)}/produce-and-stage`,
      { method: "POST", body: JSON.stringify(payload) },
    ),

  approveAndExecuteYoutubePublish: (
    channelId: string,
    recordId: string,
    reviewer: string,
    decisionNotes = "Approved via SAKHR Web OS",
  ) =>
    requestJson<Record<string, unknown>>(
      YOUTUBE_API_BASE,
      `/api/v1/console/channels/${encodeURIComponent(channelId)}/publish/${encodeURIComponent(recordId)}/approve-and-execute`,
      {
        method: "POST",
        body: JSON.stringify({ reviewer, decision_notes: decisionNotes }),
      },
    ),

  analyzeChannelLearning: (channelId: string) =>
    requestJson<Record<string, unknown>>(YOUTUBE_API_BASE, "/api/v1/youtube/learning/analyze", {
      method: "POST",
      body: JSON.stringify({ channel_id: channelId, cycle_label: "weekly_cycle" }),
    }),

  ingestYoutubeAnalytics: (channelId: string, youtubeVideoId: string) =>
    requestJson<Record<string, unknown>>(YOUTUBE_API_BASE, "/api/v1/youtube/analytics/ingest", {
      method: "POST",
      body: JSON.stringify({ channel_id: channelId, youtube_video_id: youtubeVideoId }),
    }),

  // Media Library
  listLibraryItems: (params?: { q?: string; folder?: string; media_type?: string; tag?: string }) => {
    const qs = new URLSearchParams();
    if (params?.q) qs.set("q", params.q);
    if (params?.folder) qs.set("folder", params.folder);
    if (params?.media_type) qs.set("media_type", params.media_type);
    if (params?.tag) qs.set("tag", params.tag);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<MediaLibraryItem[]>(STUDIO_API_BASE, `/api/v1/library/items${suffix}`);
  },

  listLibraryFolders: () =>
    requestJson<Array<{ folder: string; item_count: number }>>(STUDIO_API_BASE, "/api/v1/library/folders"),

  createLibraryItem: (payload: {
    title: string;
    folder: string;
    tags: string[];
    media_type: MediaLibraryItem["media_type"];
    mime_type: string;
    inline_text?: string;
  }) =>
    requestJson<MediaLibraryItem>(STUDIO_API_BASE, "/api/v1/library/items", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  uploadLibraryFile: (formData: FormData) =>
    requestJson<MediaLibraryItem>(STUDIO_API_BASE, "/api/v1/library/upload", {
      method: "POST",
      body: formData,
    }),

  getLibraryPreview: (assetId: string) =>
    requestJson<{
      asset_id: string;
      preview_url: string;
      storage_provider: string;
      cloud_status: string;
      expires_in_seconds: number;
    }>(STUDIO_API_BASE, `/api/v1/library/items/${encodeURIComponent(assetId)}/preview`),

  deleteLibraryItem: (assetId: string) =>
    requestJson<{ deleted: boolean; asset_id: string }>(
      STUDIO_API_BASE,
      `/api/v1/library/items/${encodeURIComponent(assetId)}`,
      { method: "DELETE" },
    ),

  updateLibraryItem: (
    assetId: string,
    payload: { title?: string; folder?: string; tags?: string[] },
  ) =>
    requestJson<MediaLibraryItem>(
      STUDIO_API_BASE,
      `/api/v1/library/items/${encodeURIComponent(assetId)}`,
      { method: "PATCH", body: JSON.stringify(payload) },
    ),

  // Design Profile
  getDesignProfile: () =>
    requestJson<DesignProfile>(STUDIO_API_BASE, "/api/v1/design/profile"),

  saveDesignProfile: (payload: {
    profile_id: string;
    name: string;
    theme_mode: DesignProfile["theme_mode"];
    tokens: DesignTokens;
  }) =>
    requestJson<DesignProfile>(STUDIO_API_BASE, "/api/v1/design/profile", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  // Research Discovery
  listResearchItems: (params?: { source?: string; q?: string }) => {
    const qs = new URLSearchParams();
    if (params?.source) qs.set("source", params.source);
    if (params?.q) qs.set("q", params.q);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return requestJson<ResearchItem[]>(STUDIO_API_BASE, `/api/v1/research/items${suffix}`);
  },

  discoverArxiv: (query: string, maxResults = 6) =>
    requestJson<ResearchDiscoverResponse>(STUDIO_API_BASE, "/api/v1/research/discover/arxiv", {
      method: "POST",
      body: JSON.stringify({ query, max_results: maxResults }),
    }),

  discoverRss: (feedUrl: string, maxResults = 8) =>
    requestJson<ResearchDiscoverResponse>(STUDIO_API_BASE, "/api/v1/research/discover/rss", {
      method: "POST",
      body: JSON.stringify({ feed_url: feedUrl, max_results: maxResults }),
    }),

  updateResearchTags: (itemId: string, tags: string[]) =>
    requestJson<ResearchItem>(
      STUDIO_API_BASE,
      `/api/v1/research/items/${encodeURIComponent(itemId)}/tags`,
      { method: "PATCH", body: JSON.stringify({ tags }) },
    ),

  sendResearchToProject: (itemId: string, projectTitle?: string) =>
    requestJson<{ source_item_id: string; project_id: string; title: string; scenes: number }>(
      STUDIO_API_BASE,
      `/api/v1/research/items/${encodeURIComponent(itemId)}/to-project`,
      { method: "POST", body: JSON.stringify({ project_title: projectTitle || null }) },
    ),

  // Workflows & Runs
  listWorkflowTemplates: () =>
    requestJson<
      Array<{
        template_id: string;
        name: string;
        description: string;
        nodes: WorkflowNode[];
        edges: WorkflowEdge[];
      }>
    >(STUDIO_API_BASE, "/api/v1/workflows/templates"),

  listWorkflows: () => requestJson<WorkflowDefinition[]>(STUDIO_API_BASE, "/api/v1/workflows"),

  createWorkflow: (payload: {
    name: string;
    description: string;
    nodes: WorkflowNode[];
    edges: WorkflowEdge[];
  }) =>
    requestJson<WorkflowDefinition>(STUDIO_API_BASE, "/api/v1/workflows", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  updateWorkflow: (
    workflowId: string,
    payload: {
      name?: string;
      description?: string;
      nodes?: WorkflowNode[];
      edges?: WorkflowEdge[];
    },
  ) =>
    requestJson<WorkflowDefinition>(STUDIO_API_BASE, `/api/v1/workflows/${encodeURIComponent(workflowId)}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  runWorkflow: (workflowId: string, triggerSource = "web_os") =>
    requestJson<WorkflowRunRecord>(STUDIO_API_BASE, `/api/v1/workflows/${encodeURIComponent(workflowId)}/runs`, {
      method: "POST",
      body: JSON.stringify({ trigger_source: triggerSource, inputs: {} }),
    }),

  listWorkflowRuns: (workflowId: string) =>
    requestJson<WorkflowRunRecord[]>(
      STUDIO_API_BASE,
      `/api/v1/workflows/${encodeURIComponent(workflowId)}/runs`,
    ),

  approveWorkflowStep: (
    runId: string,
    nodeId: string,
    payload: { approved: boolean; reviewer: string; notes: string },
  ) =>
    requestJson<WorkflowRunRecord>(
      STUDIO_API_BASE,
      `/api/v1/workflows/runs/${encodeURIComponent(runId)}/approve-step/${encodeURIComponent(nodeId)}`,
      { method: "POST", body: JSON.stringify(payload) },
    ),

  retryWorkflowStep: (runId: string, nodeId: string) =>
    requestJson<WorkflowRunRecord>(
      STUDIO_API_BASE,
      `/api/v1/workflows/runs/${encodeURIComponent(runId)}/retry-step/${encodeURIComponent(nodeId)}`,
      { method: "POST" },
    ),

  resumeWorkflowRun: (runId: string) =>
    requestJson<WorkflowRunRecord>(
      STUDIO_API_BASE,
      `/api/v1/workflows/runs/${encodeURIComponent(runId)}/resume`,
      { method: "POST" },
    ),

  listWorkflowRunLogs: (runId: string) =>
    requestJson<WorkflowStepLog[]>(
      STUDIO_API_BASE,
      `/api/v1/workflows/runs/${encodeURIComponent(runId)}/logs`,
    ),

  workflowRunEventsUrl: (runId: string) =>
    `${STUDIO_API_BASE}/api/v1/workflows/runs/${encodeURIComponent(runId)}/events`,
};
