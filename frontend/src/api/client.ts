import type {
  ApprovalAction,
  AuthState,
  CardButton,
  ChannelItem,
  FeedbackEntry,
  HealthInfo,
  ManualTriggerMode,
  MetricSnapshot,
  NotificationSettings,
  ProjectDetail,
  ProjectSummary,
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
    body: { code: string; lane: 'engineering' | 'growth'; tier: number; priority: number; title: string; rationale?: string },
  ) => request<TaskItem>(`/api/v1/projects/${slug}/tasks`, { method: 'POST', body: JSON.stringify(body) }),
  updateTask: (slug: string, id: number, body: Partial<TaskItem>) =>
    request<TaskItem>(`/api/v1/projects/${slug}/tasks/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

  listChannels: (slug: string) => request<ChannelItem[]>(`/api/v1/projects/${slug}/channels`),
  publishChannel: (slug: string, key: string, body: { post_url: string; event_note: string }) =>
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
  collectMetrics: (slug: string) => request<MetricSnapshot>(`/api/v1/projects/${slug}/collect`, { method: 'POST' }),

  listFeedback: (slug: string) => request<FeedbackEntry[]>(`/api/v1/projects/${slug}/feedback`),
  createFeedback: (
    slug: string,
    body: { category: FeedbackEntry['category']; source: string; content: string; source_url?: string },
  ) => request<FeedbackEntry>(`/api/v1/projects/${slug}/feedback`, { method: 'POST', body: JSON.stringify(body) }),
  updateFeedback: (slug: string, id: number, body: { status: string }) =>
    request<FeedbackEntry>(`/api/v1/projects/${slug}/feedback/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),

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
