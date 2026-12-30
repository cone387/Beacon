export interface AuthUser {
  sub: string
  username: string
  email: string
  name: string
}

export interface AuthState {
  oidc_enabled: boolean
  authenticated: boolean
  user: AuthUser | null
  login_url: string
  logout_url: string
}

export interface HealthInfo {
  ok: boolean
  projects_count: number
  pending_actions_count: number
  feishu_bridge: {
    running: boolean
    connected: boolean
    last_error: string
  }
  scheduler?: {
    enabled: boolean
    running: boolean
    metric_interval_minutes: number
    post_check_interval_minutes: number
    last_metric_run_at: string | null
    last_post_run_at: string | null
    last_error: string
  }
}

export interface TrackingConfig {
  auto_collect_enabled?: boolean
  docker_hub_repo?: string
  extra_health_urls?: string[]
  custom_metrics_url?: string
  utm_base_url?: string
  [key: string]: unknown
}

export interface ProjectSummary {
  id: number
  slug: string
  name: string
  repo: string
  local_path: string
  homepage_url: string
  demo_url: string
  phase: string
  autonomy_mode: string
  is_active: boolean
  notify_enabled: boolean
  created_at: string
  updated_at: string
  latest_stars: number
  latest_open_issues: number
  latest_site_ok: boolean | null
  pending_actions_count: number
  ready_channels_count: number
  open_feedback_count: number
  active_posts_count: number
}

export interface ProjectDetail extends ProjectSummary {
  facts_md: string
  tracking_config: TrackingConfig
}

export interface TaskItem {
  id: number
  project_id: number
  code: string
  lane: 'engineering' | 'growth'
  tier: number
  priority: number
  title: string
  status: string
  channel_key: string
  branch: string
  pr_url: string
  artifact_path: string
  rationale: string
  selected_option: string
  created_at: string
  updated_at: string
}

export interface ChannelItem {
  id: number
  project_id: number
  channel_key: string
  label: string
  url: string
  mode: string
  cooldown_days: number
  status: string
  last_posted_at: string | null
  last_post_url: string
  notes: string
  updated_at: string
  cooldown_remaining_days: number
  is_eligible: boolean
}

export interface CardButton {
  label: string
  choice: string
  type: 'primary' | 'default' | 'danger'
  extra?: Record<string, unknown>
}

export interface ApprovalAction {
  id: number
  action_id: string
  project_id: number
  project_slug: string
  project_name: string
  kind: string
  target_code: string
  title: string
  summary: string
  detail: string
  reference_url: string
  buttons: CardButton[]
  feishu_message_id: string
  status: 'pending' | 'resolved'
  choice: string
  choice_label: string
  resolved_via: string
  dispatch_status: 'none' | 'queued' | 'running' | 'done' | 'failed'
  dispatch_runner: string
  dispatch_conversation_id: string
  execution_result: string
  execution_url: string
  created_at: string
  resolved_at: string | null
  dispatched_at: string | null
  completed_at: string | null
}

export interface MetricSnapshot {
  id: number
  project_id: number
  recorded_at: string
  stars: number
  forks: number
  open_issues: number
  open_prs: number
  license_spdx: string
  site_ok: boolean
  site_latency_ms: number
  event_note: string
  extra_metrics?: Record<string, unknown>
}

export type FeedbackStatus = 'open' | 'triaged' | 'resolved' | 'ignored'

export interface FeedbackEntry {
  id: number
  project_id: number
  category: 'bug' | 'conversion_blocker' | 'feature_request' | 'testimonial'
  source: string
  content: string
  source_url: string
  status: FeedbackStatus
  linked_task_code: string
  created_at: string
  updated_at?: string | null
}

export type PostTrackingStatus = 'active' | 'paused' | 'archived' | 'deleted'

export interface PublishedPost {
  id: number
  project_id: number
  channel_key: string
  channel_label: string
  title: string
  post_url: string
  utm_url: string
  published_at: string
  tracking_status: PostTrackingStatus
  tracking_until: string | null
  last_checked_at: string | null
  is_alive: boolean
  latest_views: number
  latest_likes: number
  latest_bookmarks: number
  latest_comments: number
  latest_shares: number
  latest_clicks: number
  baseline_stars: number
  star_delta_7d: number
  notes: string
  last_error: string
  created_at: string
  updated_at: string
  age_hours: number
  remaining_track_days: number
  snapshots_count: number
  supports_auto_collect: boolean
}

export interface PostMetricSnapshot {
  id: number
  post_id: number
  recorded_at: string
  is_alive: boolean
  views: number
  likes: number
  bookmarks: number
  comments: number
  shares: number
  clicks: number
  extra_data: Record<string, unknown>
}

export interface NotificationSettings {
  feishu_enabled: boolean
  bark_enabled: boolean
  dingtalk_enabled: boolean
  notify_on_action_created: boolean
  notify_on_action_completed: boolean
  feishu_configured: boolean
  bark_configured: boolean
  dingtalk_configured: boolean
  updated_at: string | null
}

export type ManualTriggerMode = 'blitz' | 'pulse' | 'build' | 'review' | 'optimize_loop'
