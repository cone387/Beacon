import type {
  ApprovalAction,
  AuthState,
  CardButton,
  ChannelItem,
  FeedbackEntry,
  FeedbackStatus,
  HealthInfo,
  ManualTriggerMode,
  MetricSnapshot,
  NotificationSettings,
  PostMetricSnapshot,
  PostTrackingStatus,
  ProjectDetail,
  ProjectSummary,
  PublishedPost,
  TaskItem,
} from '../types'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `HTTP ${res.status}`)
  }
  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

export const api = {
  authMe: () => request<AuthState>('/api/v1/auth/me'),
  logout: () => request<{ ok: boolean; end_session_url: string }>('/api/v1/auth/logout', { method: 'POST' }),
  passwordLogin: (body: { email: string; password: string }) =>
    request<{ ok?: boolean; mfaRequired: boolean; mfaToken?: string; deviceClasses?: string[]; user?: AuthState['user'] }>(
      '/auth/password-login',
      { method: 'POST', body: JSON.stringify(body) },
    ),
  mfaVerify: (body: { mfaToken: string; code: string }) =>
    request<{ ok: boolean; user: AuthState['user'] }>('/auth/mfa-verify', { method: 'POST', body: JSON.stringify(body) }),
  sendLoginOtp: (body: { email: string }) =>
    request<{ ok: boolean; otpToken: string; cooldownSeconds: number }>('/auth/otp-login/send', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  verifyLoginOtp: (body: { otpToken: string; code: string }) =>
    request<{ ok: boolean; user: AuthState['user'] }>('/auth/otp-login/verify', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  register: (body: { email: string; name?: string; password: string }) =>
    request<{
      ok: boolean
      verificationMethod: 'otp' | 'link' | 'none'
      requiresEmailVerification: boolean
      registerToken?: string
      cooldownSeconds?: number
      message: string
    }>('/auth/register', { method: 'POST', body: JSON.stringify(body) }),
  verifyRegister: (body: { registerToken: string; code: string }) =>
    request<{ ok: boolean; user: AuthState['user'] }>('/auth/register/verify', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  forgotPassword: (body: { email: string }) =>
    request<{ ok: boolean; message: string }>('/auth/forgot-password', { method: 'POST', body: JSON.stringify(body) }),
  health: () => request<HealthInfo>('/api/v1/health'),
  listProjects: () => request<ProjectSummary[]>('/api/v1/projects'),
  getProject: (slug: string) => request<ProjectDetail>(`/api/v1/projects/${slug}`),
  createProject: (body: {
    slug: string
    name: string
    repo: string
    local_path: string
    homepage_url: string
    facts_md?: string
  }) => request<ProjectDetail>('/api/v1/projects', { method: 'POST', body: JSON.stringify(body) }),
  updateProject: (slug: string, body: Partial<ProjectDetail>) =>
    request<ProjectDetail>(`/api/v1/projects/${slug}`, { method: 'PATCH', body: JSON.stringify(body) }),

  listTasks: (slug: string) => request<TaskItem[]>(`/api/v1/projects/${slug}/tasks`),
  createTask: (
    slug: string,
    body: { code: string; lane: 'engineering' | 'growth'; tier: number; priority: number; title: string; rationale?: string; pr_url?: string },
  ) => request<TaskItem>(`/api/v1/projects/${slug}/tasks`, { method: 'POST', body: JSON.stringify(body) }),
  updateTask: (slug: string, id: number, body: Partial<TaskItem>) =>
    request<TaskItem>(`/api/v1/projects/${slug}/tasks/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteTask: (slug: string, id: number) =>
    request<void>(`/api/v1/projects/${slug}/tasks/${id}`, { method: 'DELETE' }),
  runTask: (slug: string, id: number, body?: { focus?: string }) =>
    request<ApprovalAction>(`/api/v1/projects/${slug}/tasks/${id}/run`, {
      method: 'POST',
      body: JSON.stringify(body || {}),
    }),

  listChannels: (slug: string) => request<ChannelItem[]>(`/api/v1/projects/${slug}/channels`),
  createChannel: (
    slug: string,
    body: { channel_key: string; label: string; url?: string; mode?: string; cooldown_days?: number; status?: string; notes?: string },
  ) =>
    request<ChannelItem>(`/api/v1/projects/${slug}/channels`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  updateChannel: (
    slug: string,
    key: string,
    body: { label?: string; url?: string; mode?: string; cooldown_days?: number; status?: string; notes?: string },
  ) =>
    request<ChannelItem>(`/api/v1/projects/${slug}/channels/${key}`, {
      method: 'PATCH',
      body: JSON.stringify(body),
    }),
  dispatchChannel: (slug: string, key: string, body?: { focus?: string }) =>
    request<ApprovalAction>(`/api/v1/projects/${slug}/channels/${key}/dispatch`, {
      method: 'POST',
      body: JSON.stringify(body || {}),
    }),
  publishChannel: (
    slug: string,
    key: string,
    body: { post_url: string; title?: string; event_note?: string; utm_url?: string; track_days?: number },
  ) =>
    request<ChannelItem>(`/api/v1/projects/${slug}/channels/${key}/publish`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),

  listActions: (projectSlug?: string) =>
    request<ApprovalAction[]>(projectSlug ? `/api/v1/actions?project_slug=${encodeURIComponent(projectSlug)}` : '/api/v1/actions'),
  createAction: (
    slug: string,
    body: {
      kind: string
      target_code: string
      title: string
      summary: string
      detail?: string
      reference_url?: string
      buttons: CardButton[]
      send_feishu_card: boolean
      also_remind: boolean
    },
  ) => request<ApprovalAction>(`/api/v1/projects/${slug}/actions`, { method: 'POST', body: JSON.stringify(body) }),
  resolveAction: (actionId: string, body: { choice: string; choice_label: string; resolved_via?: string }) =>
    request<ApprovalAction>(`/api/v1/actions/${actionId}/resolve`, { method: 'POST', body: JSON.stringify(body) }),
  requeueAction: (actionId: string, body?: { note?: string }) =>
    request<ApprovalAction>(`/api/v1/actions/${actionId}/requeue`, { method: 'POST', body: JSON.stringify(body || {}) }),

  listMetrics: (slug: string) => request<MetricSnapshot[]>(`/api/v1/projects/${slug}/metrics`),
  recordMetric: (
    slug: string,
    body: {
      stars?: number
      forks?: number
      open_issues?: number
      open_prs?: number
      site_ok?: boolean
      site_latency_ms?: number
      event_note?: string
      extra_metrics?: Record<string, unknown>
    },
  ) => request<MetricSnapshot>(`/api/v1/projects/${slug}/metrics`, { method: 'POST', body: JSON.stringify(body) }),
  collectMetrics: (slug: string) => request<MetricSnapshot>(`/api/v1/projects/${slug}/collect`, { method: 'POST' }),

  listFeedback: (slug: string) => request<FeedbackEntry[]>(`/api/v1/projects/${slug}/feedback`),
  createFeedback: (
    slug: string,
    body: { category: FeedbackEntry['category']; source: string; content: string; source_url?: string },
  ) => request<FeedbackEntry>(`/api/v1/projects/${slug}/feedback`, { method: 'POST', body: JSON.stringify(body) }),
  updateFeedback: (slug: string, id: number, body: { status?: FeedbackStatus; category?: FeedbackEntry['category']; content?: string }) =>
    request<FeedbackEntry>(`/api/v1/projects/${slug}/feedback/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteFeedback: (slug: string, id: number) =>
    request<void>(`/api/v1/projects/${slug}/feedback/${id}`, { method: 'DELETE' }),
  promoteFeedback: (
    slug: string,
    id: number,
    body: { lane: 'engineering' | 'growth'; code?: string; title?: string; tier?: number; priority?: number; dispatch_now?: boolean },
  ) =>
    request<{ feedback: FeedbackEntry; task: TaskItem; action: ApprovalAction | null }>(
      `/api/v1/projects/${slug}/feedback/${id}/promote`,
      { method: 'POST', body: JSON.stringify(body) },
    ),

  listPosts: (slug: string, trackingStatus?: PostTrackingStatus) =>
    request<PublishedPost[]>(
      trackingStatus
        ? `/api/v1/projects/${slug}/posts?tracking_status=${encodeURIComponent(trackingStatus)}`
        : `/api/v1/projects/${slug}/posts`,
    ),
  createPost: (
    slug: string,
    body: {
      channel_key: string
      title?: string
      post_url: string
      utm_url?: string
      track_days?: number
      notes?: string
      update_channel?: boolean
    },
  ) => request<PublishedPost>(`/api/v1/projects/${slug}/posts`, { method: 'POST', body: JSON.stringify(body) }),
  updatePost: (
    slug: string,
    postId: number,
    body: { title?: string; post_url?: string; utm_url?: string; tracking_status?: PostTrackingStatus; notes?: string },
  ) => request<PublishedPost>(`/api/v1/projects/${slug}/posts/${postId}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deletePost: (slug: string, postId: number) =>
    request<void>(`/api/v1/projects/${slug}/posts/${postId}`, { method: 'DELETE' }),
  listPostSnapshots: (slug: string, postId: number) =>
    request<PostMetricSnapshot[]>(`/api/v1/projects/${slug}/posts/${postId}/snapshots`),
  addPostSnapshot: (
    slug: string,
    postId: number,
    body: {
      is_alive?: boolean
      views?: number
      likes?: number
      bookmarks?: number
      comments?: number
      shares?: number
      clicks?: number
      new_comments?: string[]
      sync_comments_to_feedback?: boolean
    },
  ) =>
    request<PublishedPost>(`/api/v1/projects/${slug}/posts/${postId}/snapshots`, {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  collectPost: (slug: string, postId: number) =>
    request<PublishedPost>(`/api/v1/projects/${slug}/posts/${postId}/collect`, { method: 'POST' }),
  collectAllPosts: (slug: string) =>
    request<{ ok: boolean; collected: number; skipped: number; total_active: number }>(
      `/api/v1/projects/${slug}/posts/collect-all`,
      { method: 'POST' },
    ),

  triggerProjectRun: (slug: string, body: { mode: ManualTriggerMode; focus?: string; title?: string }) =>
    request<ApprovalAction>(`/api/v1/projects/${slug}/trigger`, { method: 'POST', body: JSON.stringify(body) }),

  getNotificationSettings: () => request<NotificationSettings>('/api/v1/settings/notifications'),
  updateNotificationSettings: (body: Partial<NotificationSettings>) =>
    request<NotificationSettings>('/api/v1/settings/notifications', { method: 'PATCH', body: JSON.stringify(body) }),
  testNotification: (body: { channel: 'feishu' | 'bark' | 'dingtalk' | 'all'; message?: string }) =>
    request<{ ok: boolean; results: Array<{ channel: string; status: string; detail?: string }> }>(
      '/api/v1/settings/notifications/test',
      { method: 'POST', body: JSON.stringify(body) },
    ),
}
