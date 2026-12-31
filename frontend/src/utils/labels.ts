export const AUTONOMY_LABEL: Record<string, string> = {
  autonomous_first: '全自动推进',
  semi_auto: '半自动协同',
  manual: '手动管理',
}

export const PHASE_LABEL: Record<string, string> = {
  'phase-1-foundation-and-seed-launch': '冷启动与种子用户期',
  'phase-1-seed-users-and-funnel-polish': '种子用户与漏斗打磨期',
  'seed-launch': '冷启动推广期',
  'launch-blitz': '集中铺量冲刺期',
  'track-and-iterate': '追踪反馈与迭代期',
  growth: '成长期',
}

export const TASK_STATUS_LABEL: Record<string, string> = {
  pending: '待开始',
  awaiting_approval: '待确认',
  approved: '已确认',
  in_progress: '进行中',
  draft_ready: '草稿就绪',
  pr_opened: 'PR 待合并',
  pr_open: 'PR 待合并',
  merging: '合并中',
  merged: '已合并',
  done: '已完成',
  deferred: '已暂缓',
  closed: '已关闭',
  backlog: '储备中',
}

export const CHANNEL_MODE_LABEL: Record<string, string> = {
  autonomous_browser_with_handoff: '浏览器自动发布',
  autonomous_github_api: 'GitHub 自动提交',
  manual: '手动发布',
}

export const CHANNEL_STATUS_LABEL: Record<string, string> = {
  ready: '可发布',
  blocked_invite: '需邀请码（暂跳过）',
  blocked_invite_code: '需邀请码（暂跳过）',
  blocked_account: '账号受限（暂跳过）',
  paused: '已暂停',
  phase_2_after_live_demo: '下阶段再发',
  phase_2_after_ios_store: 'iOS 上架后发布',
  phase_2_after_en_landing: '英文官网上线后发布',
}

export const FEEDBACK_CATEGORY_LABEL: Record<string, string> = {
  feature_request: '功能建议',
  conversion_blocker: '转化卡点',
  bug: '问题反馈',
  testimonial: '用户好评',
}

export const AGENT_ROLE_LABEL: Record<string, string> = {
  analyst: '指标与归因分析师',
  strategist: '增长策略与实验官',
  content: '多策略内容分发',
  cro: '漏斗工程优化师',
  community: '互动与口碑运营',
}

export const EXPERIMENT_STATUS_LABEL: Record<string, string> = {
  proposed: '待审核',
  running: '实验进行中',
  evaluating: '已到期待裁决',
  won: '已验证有效',
  lost: '未达目标',
  mutated: '已变异迭代',
  cancelled: '已驳回/取消',
}

export const METRIC_KEY_LABEL: Record<string, string> = {
  registered_users: '总注册用户',
  new_users_7d: '7日新增注册',
  new_users_24h: '24h新增注册',
  wau: '7日活跃',
  dau: '日活',
  activated_users: '已激活用户',
  paid_users: '付费用户',
  core_actions_7d: '7日核心产出',
  stars: 'GitHub Stars',
  gh_unique_visitors_14d: '14日独立访客',
}

export const MEMORY_TYPE_LABEL: Record<string, string> = {
  winning_playbook: '有效打法',
  anti_pattern: '避坑教训',
  insight: '数据洞察',
}

export const RESOLVED_VIA_LABEL: Record<string, string> = {
  web_ui: '网页看板',
  feishu_card: '飞书卡片',
  scheduler: '定时自动调度',
  api: '自动化接口',
}

export function formatAutonomy(mode: string): string {
  return AUTONOMY_LABEL[mode] || mode
}

export function formatPhase(phase: string): string {
  return PHASE_LABEL[phase] || phase
}

export function formatTaskStatus(status: string): string {
  return TASK_STATUS_LABEL[status] || status
}

export function formatChannelMode(mode: string): string {
  return CHANNEL_MODE_LABEL[mode] || mode
}

export function formatChannelStatus(status: string): string {
  return CHANNEL_STATUS_LABEL[status] || status
}

export function formatFeedbackCategory(cat: string): string {
  return FEEDBACK_CATEGORY_LABEL[cat] || cat
}

export function formatAgentRole(role: string): string {
  return AGENT_ROLE_LABEL[role] || role
}

export function formatExperimentStatus(status: string): string {
  return EXPERIMENT_STATUS_LABEL[status] || status
}

export function formatMetricKey(key: string): string {
  return METRIC_KEY_LABEL[key] || key
}

export function formatMemoryType(t: string): string {
  return MEMORY_TYPE_LABEL[t] || t
}

export function formatResolvedVia(via: string): string {
  return RESOLVED_VIA_LABEL[via] || '系统处理'
}
