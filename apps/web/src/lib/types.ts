export type CapabilityStatus =
  | "LIVE"
  | "CREDENTIALS_REQUIRED"
  | "EXTERNAL_GPU_REQUIRED"
  | "DEV_MOCK";

export interface ProviderHealthResult {
  provider_id: string;
  display_name: string;
  modality: "text" | "image" | "voice" | "video";
  status: CapabilityStatus;
  configured: boolean;
  reachable?: boolean | null;
  model?: string | null;
  detail: string;
  env_vars_required: string[];
}

export interface OperatorPrincipal {
  operator_id: string;
  role: string;
  auth_mode: string;
  issued_at?: string | null;
  expires_at?: string | null;
}

export interface CapabilityItem {
  id: string;
  name: string;
  category: string;
  status: CapabilityStatus;
  provider: string;
  detail: string;
  env_vars_required: string[];
}

export interface SystemCapabilitiesResponse {
  service: string;
  environment: string;
  auth_required: boolean;
  storage_backend: string;
  cloud_storage_configured?: boolean;
  live_youtube_allowed?: boolean;
  summary: {
    live: number;
    credentials_required: number;
    external_gpu_required: number;
  };
  capabilities: CapabilityItem[];
  providers?: ProviderHealthResult[];
}

export interface AuthBootstrapResponse {
  access_token: string;
  token_type: string;
  operator_id: string;
  role: string;
  expires_at: string;
  auth_mode: string;
}

export interface CharacterSpec {
  character_id: string;
  name: string;
  role: string;
  archetype: string;
  visual_description: string;
  voice_profile: string;
  motivations: string[];
  constraints: string[];
}

export interface EnvironmentSpec {
  environment_id: string;
  name: string;
  setting_type: string;
  era_or_tech_level: string;
  atmosphere: string;
  lighting_palette: string;
  key_landmarks: string[];
  audio_ambience: string;
}

export interface ShotSpec {
  shot_id: string;
  shot_number: number;
  shot_type: string;
  camera_movement: string;
  duration_seconds: number;
  visual_prompt: string;
  dialogue_or_narration?: string | null;
  character_ids: string[];
  audio_cues: string[];
}

export interface SceneSpec {
  scene_id: string;
  scene_number: number;
  title: string;
  environment_id: string;
  summary: string;
  dramatic_beat: string;
  screenplay_text: string;
  estimated_duration_seconds: number;
  shots: ShotSpec[];
}

export interface StudioProjectSummary {
  project_id: string;
  title: string;
  logline: string;
  target_format: string;
  target_duration_seconds: number;
  characters: CharacterSpec[];
  environments: EnvironmentSpec[];
  scenes: SceneSpec[];
  research: {
    core_premise: string;
    scientific_anchors: string[];
    visual_references: string[];
    narrative_risks: string[];
  };
  continuity_anchors: Array<{
    shot_id: string;
    scene_id: string;
    primary_character_id?: string | null;
    environment_id: string;
    anchor_hash?: string;
    prompt_suffix?: string;
  }>;
  assets?: Array<{
    asset_id: string;
    project_id: string;
    scene_id?: string | null;
    shot_id?: string | null;
    asset_type: string;
    file_path: string;
    duration_seconds?: number | null;
    model_id?: string | null;
  }>;
}

export interface ApprovalGateItem {
  kind: string;
  target_id: string;
  approve_url: string;
  stage: string;
  qa_passed?: boolean | null;
  approval: {
    approval_id: string;
    job_id: string;
    stage: string;
    requested_action: string;
    reason: string;
    status: string;
    created_at: string;
  };
}

export interface StudioBundleStatus {
  bundle_job_id: string;
  idempotency_key: string;
  project_id?: string | null;
  state: string;
  current_stage: string;
  qa_passed?: boolean | null;
  qa_report?: Record<string, unknown> | null;
  shot_progress: {
    total_shots: number;
    completed_shots: number;
  };
  final_video_asset_id?: string | null;
  srt_asset_id?: string | null;
  thumbnail_asset_id?: string | null;
  created_at: string;
  updated_at: string;
}

export interface ModelEntry {
  model_id: string;
  provider: string;
  display_name: string;
  modality: string;
  license: string;
  license_notes: string;
  commercial_allowed: boolean;
  vram_required_gb: number;
  requires_gpu_worker: boolean;
  local_capable: boolean;
  enabled_in_milestone_1: boolean;
  enabled_in_milestone_2: boolean;
  requires_api_key_env?: string | null;
  capabilities: string[];
}

export interface StudioConsoleSummary {
  service: string;
  projects: StudioProjectSummary[];
  models: ModelEntry[];
  model_quota_usage: Array<{ model_id: string; usage_date: string; request_count: number }>;
  jobs: Array<{
    job_id: string;
    project_id?: string | null;
    state: string;
    current_stage: string;
    created_at: string;
  }>;
  bundles: StudioBundleStatus[];
  approval_queue: ApprovalGateItem[];
  patch_proposals: Array<{
    proposal_id: string;
    target_path: string;
    status: string;
    summary?: string;
  }>;
}

export interface YouTubeChannelSummary {
  channel_id: string;
  title: string;
  handle: string;
}

export interface YouTubeConsoleOverview {
  service: string;
  channels: YouTubeChannelSummary[];
  active_channel: {
    channel_id: string;
    title: string;
    handle: string;
    default_privacy: string;
    live_publish_allowed: boolean;
    status: string;
  } | null;
  publishing_records: Array<{
    id: string;
    channel_id: string;
    bundle_id: string;
    youtube_video_id?: string | null;
    title: string;
    description: string;
    tags: string[];
    privacy_status: string;
    status: string;
    created_at: string;
  }>;
  pending_approvals: Array<{
    record_id: string;
    bundle_id: string;
    channel_id: string;
    title: string;
    privacy_status: string;
    approval: {
      approval_id: string;
      requested_action: string;
      reason: string;
      status: string;
    };
  }>;
  analytics_snapshots: Array<{
    id: string;
    youtube_video_id: string;
    snapshot_date: string;
    views: number;
    watch_time_minutes: number;
    average_view_duration_sec: number;
    ctr?: number | null;
    likes: number;
    comments_count: number;
  }>;
  recommendations: Array<{
    id: string;
    cycle_label: string;
    findings: string[];
    proposed_adjustments: Record<string, unknown>;
    confidence_note: string;
    created_at: string;
  }>;
  quotas: Array<{
    usage_date: string;
    bucket_name: string;
    units_used: number;
    daily_limit: number;
  }>;
  strategies: Array<{
    strategy_id: string;
    working_title: string;
    target_format: string;
    target_duration_seconds: number;
    audience_hook: string;
    thumbnail_concept: string;
    studio_prompt: string;
    tags: string[];
  }>;
  trend_reports: Array<{
    report_id: string;
    seed_domain: string;
    generated_at: string;
    signals: Array<{
      topic: string;
      niche: string;
      demand_score: number;
      competition_level: string;
      hook_angles: string[];
      rationale: string;
    }>;
  }>;
}

export interface MediaLibraryItem {
  asset_id: string;
  project_id?: string | null;
  title: string;
  folder: string;
  tags: string[];
  media_type: "video" | "image" | "audio" | "subtitle" | "document";
  mime_type: string;
  storage_provider: string;
  storage_key: string;
  size_bytes: number;
  sha256_hash?: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
  updated_at: string;
}

export interface DesignTokens {
  color_scheme: "dark" | "light";
  bg_canvas: string;
  bg_surface: string;
  bg_elevated: string;
  accent_primary: string;
  accent_secondary: string;
  accent_emerald: string;
  accent_amber: string;
  accent_magenta: string;
  text_primary: string;
  text_muted: string;
  border_radius_px: number;
  glow_intensity: number;
  surface_opacity: number;
  glass_blur_px: number;
  density: "compact" | "comfortable" | "spacious";
  font_scale: number;
  reduced_motion: boolean;
}

export interface DesignProfile {
  profile_id: string;
  name: string;
  theme_mode: "command-midnight" | "studio-obsidian" | "youtube-cobalt" | "aurora-graph";
  tokens: DesignTokens;
  updated_by: string;
  updated_at: string;
}

export interface ResearchItem {
  item_id: string;
  source: "arxiv" | "rss";
  external_id: string;
  title: string;
  summary: string;
  url: string;
  authors: string[];
  tags: string[];
  published_at?: string | null;
  fetched_at: string;
}

export interface ResearchDiscoverResponse {
  source: string;
  fetch_status: string;
  fetched_count: number;
  items: ResearchItem[];
  error_detail?: string | null;
}

export interface WorkflowNode {
  id: string;
  type: string;
  label: string;
  position: { x: number; y: number };
  config: Record<string, unknown>;
}

export interface WorkflowEdge {
  id: string;
  source: string;
  target: string;
  source_handle?: string | null;
  target_handle?: string | null;
}

export interface WorkflowDefinition {
  workflow_id: string;
  name: string;
  description: string;
  nodes: WorkflowNode[];
  edges: WorkflowEdge[];
  created_at: string;
  updated_at: string;
}

export interface WorkflowRunEvent {
  seq: number;
  node_id: string;
  node_label: string;
  node_type: string;
  status: string;
  capability_status: CapabilityStatus | string;
  message: string;
  output: Record<string, unknown>;
  timestamp: string;
}

export interface WorkflowRunRecord {
  run_id: string;
  workflow_id: string;
  status: string;
  trigger_source: string;
  pending_node_id?: string | null;
  node_states?: Record<string, string>;
  events: WorkflowRunEvent[];
  output: Record<string, unknown>;
  started_at: string;
  finished_at?: string | null;
}

export interface WorkflowStepLog {
  log_id: string;
  run_id: string;
  workflow_id: string;
  node_id: string;
  node_label: string;
  node_type: string;
  attempt: number;
  status: string;
  capability_status: CapabilityStatus | string;
  message: string;
  output: Record<string, unknown>;
  created_at: string;
}
