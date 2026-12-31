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
    has_error?: boolean
  }
  scheduler?: {
    enabled: boolean
    running: boolean
    metric_interval_minutes: number
    post_check_interval_minutes: number
    experiment_eval_interval_minutes?: number
    last_metric_run_at: string | null
    last_post_run_at: string | null
    last_experiment_eval_at?: string | null
    has_error?: boolean
  }
}

export interface TrackingConfig {
  auto_collect_enabled?: boolean
  product_adapter?: string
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
  north_star_metric: string
  is_active: boolean
  notify_enabled: boolean
  created_at: string
  updated_at: string
  latest_stars: number
  latest_open_issues: number
  latest_site_ok: boolean | null
  latest_registered_users: number
  latest_new_users_7d: number
  latest_dau: number
  latest_wau: number
  latest_activated_users: number
  latest_paid_users: number
  latest_core_actions_7d: number
  pending_actions_count: number
  ready_channels_count: number
  open_feedback_count: number
  active_posts_count: number
  running_experiments_count: number
  proposed_experiments_count: number
  playbook_count: number
}

export interface ProjectDetail extends ProjectSummary {
  facts_md: string
  tracking_config: TrackingConfig
  product_db_connected: boolean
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
  registered_users: number
  new_users_24h: number
  new_users_7d: number
  dau: number
  wau: number
  activated_users: number
  paid_users: number
  core_actions_7d: number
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

export type AgentRole = 'analyst' | 'strategist' | 'content' | 'cro' | 'community'

export type ExperimentStatus = 'proposed' | 'running' | 'evaluating' | 'won' | 'lost' | 'mutated' | 'cancelled'

export interface GrowthExperiment {
  id: number
  project_id: number
  code: string
  title: string
  agent_role: AgentRole
  strategy_tag: string
  hypothesis: string
  execution_plan: string
  target_metric: string
  baseline_value: number
  target_value: number
  actual_value: number | null
  live_metric_value: number
  progress_pct: number
  observation_days: number
  status: ExperimentStatus
  verdict_summary: string
  next_mutation: string
  parent_experiment_id: number | null
  linked_task_code: string
  linked_post_id: number | null
  started_at: string | null
  evaluate_at: string | null
  completed_at: string | null
  created_at: string
  updated_at: string
  days_remaining: number
  is_due_for_eval: boolean
}

export type StrategyMemoryType = 'winning_playbook' | 'anti_pattern' | 'insight'

export interface StrategyMemory {
  id: number
  project_id: number
  memory_type: StrategyMemoryType
  agent_role: AgentRole
  strategy_tag: string
  title: string
  content: string
  evidence: string
  confidence: number
  source_experiment_code: string
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface AgentBottleneck {
  severity: 'critical' | 'high' | 'medium'
  recommended_role: AgentRole
  signal: string
}

export interface AgentContext {
  bottlenecks: AgentBottleneck[]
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

export type ManualTriggerMode =
  | 'blitz'
  | 'pulse'
  | 'build'
  | 'review'
  | 'optimize_loop'
  | AgentRole
