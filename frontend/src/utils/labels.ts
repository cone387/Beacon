export const AUTONOMY_LABEL: Record<string, string> = {
  autonomous_first: '全自动推进',
  semi_auto: '半自动协同',
  manual: '手动管理',
}

export const PHASE_LABEL: Record<string, string> = {
  'phase-1-foundation-and-seed-launch': '集中铺量期',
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
  blocked_account: '账号受限（暂跳过）',
  paused: '已暂停',
  phase_2_after_live_demo: '下阶段再发',
}

export const FEEDBACK_CATEGORY_LABEL: Record<string, string> = {
  feature_request: '功能建议',
  conversion_blocker: '转化卡点',
  bug: '问题反馈',
  testimonial: '用户好评',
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
