import { useCallback, useEffect, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router-dom'
import {
  Activity,
  Archive,
  ArrowLeft,
  ArrowRightCircle,
  Bell,
  BellOff,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  Clock,
  Copy,
  CreditCard,
  ExternalLink,
  EyeOff,
  FileText,
  FlaskConical,
  GitPullRequest,
  Globe,
  MessageSquare,
  PauseCircle,
  Pencil,
  Play,
  Plus,
  RefreshCw,
  RotateCcw,
  Send,
  Settings2,
  Star,
  Trash2,
  Users,
  Zap,
} from 'lucide-react'
import { api } from '../api/client'
import { ExperimentsPanel } from '../components/ExperimentsPanel'
import { MetricChart } from '../components/MetricChart'
import { ModalFrame } from '../components/ModalFrame'
import { PostsTrackingPanel, buildClientUtmUrl } from '../components/PostsTrackingPanel'
import {
  formatAutonomy,
  formatChannelMode,
  formatChannelStatus,
  formatFeedbackCategory,
  formatMetricKey,
  formatPhase,
  formatResolvedVia,
  formatTaskStatus,
} from '../utils/labels'
import type {
  AgentBottleneck,
  ApprovalAction,
  ChannelItem,
  FeedbackEntry,
  FeedbackStatus,
  GrowthExperiment,
  ManualTriggerMode,
  MetricSnapshot,
  ProjectDetail,
  PublishedPost,
  StrategyMemory,
  TaskItem,
} from '../types'

type TabKey = 'board' | 'experiments' | 'posts' | 'approvals' | 'channels' | 'feedback' | 'facts'
type FeedbackFilter = 'open' | 'triaged' | 'resolved' | 'ignored' | 'all'

const ARCHIVED_TASK_STATUSES = new Set(['merged', 'done', 'deferred', 'closed'])

const STATUS_STYLE: Record<string, string> = {
  pending: 'bg-slate-100 text-slate-700',
  awaiting_approval: 'bg-amber-100 text-amber-800',
  approved: 'bg-indigo-100 text-indigo-800',
  in_progress: 'bg-sky-100 text-sky-800',
  draft_ready: 'bg-sky-100 text-sky-800',
  pr_opened: 'bg-violet-100 text-violet-800',
  merging: 'bg-indigo-100 text-indigo-800',
  merged: 'bg-emerald-100 text-emerald-800',
  done: 'bg-emerald-100 text-emerald-800',
  deferred: 'bg-slate-100 text-slate-500 line-through',
  closed: 'bg-slate-100 text-slate-500',
  backlog: 'bg-slate-100 text-slate-500',
}

const FEEDBACK_STATUS_BADGE: Record<FeedbackStatus, { label: string; cls: string }> = {
  open: { label: '待处理', cls: 'bg-amber-100 text-amber-800' },
  triaged: { label: '已转任务', cls: 'bg-indigo-100 text-indigo-700' },
  resolved: { label: '已解决', cls: 'bg-emerald-100 text-emerald-700' },
  ignored: { label: '已忽略', cls: 'bg-slate-100 text-slate-500' },
}

const DISPATCH_BADGE: Record<string, { label: string; cls: string }> = {
  queued: { label: '排队待本机执行', cls: 'bg-sky-100 text-sky-800' },
  running: { label: '本机执行中', cls: 'bg-indigo-100 text-indigo-800' },
  done: { label: '已执行完成', cls: 'bg-emerald-100 text-emerald-800' },
  failed: { label: '执行失败', cls: 'bg-rose-100 text-rose-800' },
  none: { label: '未派发', cls: 'bg-slate-100 text-slate-600' },
}

function getStaleDays(isoDate: string): number {
  const diffMs = Date.now() - new Date(isoDate).getTime()
  return Math.max(0, Math.floor(diffMs / 86400000))
}

interface Props {
  onToast: (msg: string) => void
  onGlobalChange: () => void
}

export function ProjectDetailPage({ onToast, onGlobalChange }: Props) {
  const { slug = '' } = useParams<{ slug: string }>()
  const [searchParams, setSearchParams] = useSearchParams()
  const initialTab = (searchParams.get('tab') as TabKey | null) || 'board'
  const validTabs: TabKey[] = ['board', 'experiments', 'posts', 'approvals', 'channels', 'feedback', 'facts']
  const [project, setProject] = useState<ProjectDetail | null>(null)
  const [tasks, setTasks] = useState<TaskItem[]>([])
  const [channels, setChannels] = useState<ChannelItem[]>([])
  const [actions, setActions] = useState<ApprovalAction[]>([])
  const [metrics, setMetrics] = useState<MetricSnapshot[]>([])
  const [feedback, setFeedback] = useState<FeedbackEntry[]>([])
  const [posts, setPosts] = useState<PublishedPost[]>([])
  const [experiments, setExperiments] = useState<GrowthExperiment[]>([])
  const [memories, setMemories] = useState<StrategyMemory[]>([])
  const [bottlenecks, setBottlenecks] = useState<AgentBottleneck[]>([])
  const [tab, setTabState] = useState<TabKey>(validTabs.includes(initialTab) ? initialTab : 'board')
  const setTab = (next: TabKey) => {
    setTabState(next)
    setSearchParams(next === 'board' ? {} : { tab: next }, { replace: true })
  }
  useEffect(() => {
    const t = searchParams.get('tab') as TabKey | null
    if (t && validTabs.includes(t)) {
      setTabState(t)
    } else if (!t) {
      setTabState('board')
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, searchParams])
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)

  // Swimlane archived visibility
  const [showArchivedEng, setShowArchivedEng] = useState(false)
  const [showArchivedGrowth, setShowArchivedGrowth] = useState(false)

  // Task create / edit modals
  const [showNewTask, setShowNewTask] = useState(false)
  const [newTask, setNewTask] = useState<{
    code: string
    lane: 'engineering' | 'growth'
    tier: number
    priority: number
    title: string
    rationale: string
    pr_url: string
  }>({ code: '', lane: 'engineering', tier: 1, priority: 5, title: '', rationale: '', pr_url: '' })

  const [editTask, setEditTask] = useState<TaskItem | null>(null)

  // Channel publish / create modals
  const [publishTarget, setPublishTarget] = useState<ChannelItem | null>(null)
  const [publishTitle, setPublishTitle] = useState('')
  const [publishUrl, setPublishUrl] = useState('')
  const [publishNote, setPublishNote] = useState('')
  const [publishTrackDays, setPublishTrackDays] = useState(7)
  const [showNewChannel, setShowNewChannel] = useState(false)
  const [newChannel, setNewChannel] = useState({
    channel_key: '',
    label: '',
    url: '',
    mode: 'autonomous_browser_with_handoff',
    cooldown_days: 14,
  })

  // Feedback pool state
  const [fbFilter, setFbFilter] = useState<FeedbackFilter>('open')
  const [newFb, setNewFb] = useState<{
    category: FeedbackEntry['category']
    source: string
    content: string
    source_url: string
  }>({
    category: 'feature_request',
    source: 'v2ex',
    content: '',
    source_url: '',
  })
  const [promoteTarget, setPromoteTarget] = useState<FeedbackEntry | null>(null)
  const [promoteForm, setPromoteForm] = useState<{
    lane: 'engineering' | 'growth'
    title: string
    tier: number
    priority: number
    dispatch_now: boolean
  }>({ lane: 'engineering', title: '', tier: 1, priority: 5, dispatch_now: false })

  // Custom business metric modal
  const [showBizMetricModal, setShowBizMetricModal] = useState(false)
  const [bizForm, setBizForm] = useState({
    event_note: '',
    registered_users: '',
    wau: '',
    dau: '',
    activated_users: '',
    paid_users: '',
    customKey: '',
    customVal: '',
  })

  // Facts & tracking config
  const [factsDraft, setFactsDraft] = useState('')
  const [trackingForm, setTrackingForm] = useState({
    north_star_metric: 'registered_users',
    product_adapter: '',
    auto_collect_enabled: true,
    docker_hub_repo: '',
    extra_health_urls_text: '',
    custom_metrics_url: '',
    utm_base_url: '',
  })

  // Manual trigger modal
  const [showRunModal, setShowRunModal] = useState(false)
  const [runMode, setRunMode] = useState<ManualTriggerMode>('strategist')
  const [runFocus, setRunFocus] = useState('')

  const load = useCallback(async () => {
    if (!slug) return
    setLoading(true)
    try {
      const [detail, t, c, a, m, f, ps, exps, mems, ctx] = await Promise.all([
        api.getProject(slug),
        api.listTasks(slug),
        api.listChannels(slug),
        api.listActions(slug),
        api.listMetrics(slug),
        api.listFeedback(slug),
        api.listPosts(slug),
        api.listExperiments(slug),
        api.listMemories(slug),
        api.getAgentContext(slug),
      ])
      setProject(detail)
      setFactsDraft(detail.facts_md)
      const cfg = detail.tracking_config || {}
      setTrackingForm({
        north_star_metric: detail.north_star_metric || 'registered_users',
        product_adapter: String(cfg.product_adapter || ''),
        auto_collect_enabled: cfg.auto_collect_enabled !== false,
        docker_hub_repo: String(cfg.docker_hub_repo || ''),
        extra_health_urls_text: Array.isArray(cfg.extra_health_urls) ? cfg.extra_health_urls.join('\n') : '',
        custom_metrics_url: String(cfg.custom_metrics_url || ''),
        utm_base_url: String(cfg.utm_base_url || ''),
      })
      setTasks(t)
      setChannels(c)
      setActions(a)
      setMetrics(m)
      setFeedback(f)
      setPosts(ps)
      setExperiments(exps)
      setMemories(mems)
      setBottlenecks(ctx.bottlenecks || [])
    } catch (e) {
      onToast(`加载项目失败: ${(e as Error).message}`)
    } finally {
      setLoading(false)
    }
  }, [slug, onToast])

  useEffect(() => {
    load()
  }, [load])

  const handleCollect = async () => {
    setBusy(true)
    try {
      const snap = await api.collectMetrics(slug)
      await load()
      onGlobalChange()
      const synced = Array.isArray(snap.extra_metrics?.synced_prs) ? snap.extra_metrics?.synced_prs.length : 0
      onToast(
        synced > 0
          ? `已采集最新多维指标，并自动同步 ${synced} 个已合并/关闭 PR 状态`
          : '已采集最新 GitHub 指标、流量与健康状态',
      )
    } catch (e) {
      onToast(`采集失败: ${(e as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCreateTask = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api.createTask(slug, newTask)
      setShowNewTask(false)
      setNewTask({ code: '', lane: 'engineering', tier: 1, priority: 5, title: '', rationale: '', pr_url: '' })
      await load()
      onToast('已添加任务')
    } catch (err) {
      onToast(`添加失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleSaveEditTask = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!editTask) return
    setBusy(true)
    try {
      await api.updateTask(slug, editTask.id, {
        title: editTask.title,
        status: editTask.status,
        tier: editTask.tier,
        priority: editTask.priority,
        pr_url: editTask.pr_url,
        rationale: editTask.rationale,
      })
      setEditTask(null)
      await load()
      onToast('任务已更新')
    } catch (err) {
      onToast(`更新失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleQuickTaskStatus = async (t: TaskItem, status: string, toastMsg: string) => {
    setBusy(true)
    try {
      await api.updateTask(slug, t.id, { status })
      await load()
      onToast(toastMsg)
    } catch (err) {
      onToast(`更新失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleDeleteTask = async (t: TaskItem) => {
    if (!window.confirm(`确认删除任务 ${t.code} · ${t.title}？`)) return
    setBusy(true)
    try {
      await api.deleteTask(slug, t.id)
      await load()
      onToast(`已删除任务 ${t.code}`)
    } catch (err) {
      onToast(`删除失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleRunTaskNow = async (t: TaskItem) => {
    setBusy(true)
    try {
      await api.runTask(slug, t.id)
      await load()
      onGlobalChange()
      onToast(`已一键派发 ${t.code}，本机执行器将在 1 分钟内认领执行`)
    } catch (err) {
      onToast(`派发失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleSendApprovalCard = async (task: TaskItem) => {
    setBusy(true)
    try {
      await api.createAction(slug, {
        kind: task.lane === 'engineering' ? 'approve_proposal' : 'approve_growth',
        target_code: task.code,
        title: `确认推进 ${task.code} · ${task.title}`,
        summary: task.rationale || `请确认是否推进 ${task.code}：${task.title}`,
        reference_url: task.pr_url || project?.homepage_url || '',
        buttons: [
          { label: '✅ 同意执行', choice: 'approve', type: 'primary' },
          { label: '⏸ 暂缓', choice: 'defer', type: 'danger' },
        ],
        send_feishu_card: true,
        also_remind: true,
      })
      await load()
      onGlobalChange()
      onToast(`已发送 ${task.code} 飞书确认卡片`)
    } catch (err) {
      onToast(`发送卡片失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleResolveAction = async (action: ApprovalAction, choice: string, choiceLabel: string) => {
    setBusy(true)
    try {
      await api.resolveAction(action.action_id, { choice, choice_label: choiceLabel, resolved_via: 'web_ui' })
      await load()
      onGlobalChange()
      onToast(`已确认：${choiceLabel}`)
    } catch (err) {
      onToast(`操作失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleRequeueAction = async (action: ApprovalAction) => {
    setBusy(true)
    try {
      await api.requeueAction(action.action_id, { note: '从工作台重试派发给本机 Agent' })
      await load()
      onToast(`已重新派发 ${action.action_id}`)
    } catch (err) {
      onToast(`重试失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleDispatchChannel = async (ch: ChannelItem) => {
    setBusy(true)
    try {
      await api.dispatchChannel(slug, ch.channel_key)
      await load()
      onGlobalChange()
      onToast(`已派发 Agent 发布「${ch.label}」，完成后将自动回填链接并开启追踪`)
    } catch (err) {
      onToast(`派发失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleSetChannelStatus = async (ch: ChannelItem, status: string, notes: string) => {
    setBusy(true)
    try {
      await api.updateChannel(slug, ch.channel_key, { status, notes })
      await load()
      onGlobalChange()
      onToast(`已更新「${ch.label}」状态`)
    } catch (err) {
      onToast(`更新失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCreateChannel = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api.createChannel(slug, {
        channel_key: newChannel.channel_key.trim().toLowerCase().replace(/[^a-z0-9_-]/g, '_'),
        label: newChannel.label.trim(),
        url: newChannel.url.trim(),
        mode: newChannel.mode,
        cooldown_days: Number(newChannel.cooldown_days) || 14,
      })
      setShowNewChannel(false)
      setNewChannel({ channel_key: '', label: '', url: '', mode: 'autonomous_browser_with_handoff', cooldown_days: 14 })
      await load()
      onGlobalChange()
      onToast('已新增推广渠道')
    } catch (err) {
      onToast(`新增渠道失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleMarkPublished = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!publishTarget) return
    setBusy(true)
    try {
      const utmBase = String(project?.tracking_config?.utm_base_url || project?.homepage_url || '')
      const utmUrl = buildClientUtmUrl(utmBase, publishTarget.channel_key, slug)
      await api.publishChannel(slug, publishTarget.channel_key, {
        post_url: publishUrl,
        title: publishTitle.trim() || publishNote.trim() || `发布至 ${publishTarget.label}`,
        event_note: publishNote || `发布至 ${publishTarget.label}`,
        utm_url: utmUrl,
        track_days: publishTrackDays,
      })
      setPublishTarget(null)
      setPublishTitle('')
      setPublishUrl('')
      setPublishNote('')
      setPublishTrackDays(7)
      await load()
      onGlobalChange()
      onToast(`已补录发帖：开启 ${publishTarget.cooldown_days} 天防刷屏间隔与 ${publishTrackDays} 天效果追踪`)
    } catch (err) {
      onToast(`补录失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleSaveFacts = async () => {
    setBusy(true)
    try {
      await api.updateProject(slug, { facts_md: factsDraft })
      onToast('产品资料库已保存')
    } catch (err) {
      onToast(`保存失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleSaveTrackingConfig = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const extraUrls = trackingForm.extra_health_urls_text
        .split('\n')
        .map((s) => s.trim())
        .filter(Boolean)
      await api.updateProject(slug, {
        north_star_metric: trackingForm.north_star_metric,
        tracking_config: {
          auto_collect_enabled: trackingForm.auto_collect_enabled,
          product_adapter: trackingForm.product_adapter.trim(),
          docker_hub_repo: trackingForm.docker_hub_repo.trim(),
          extra_health_urls: extraUrls,
          custom_metrics_url: trackingForm.custom_metrics_url.trim(),
          utm_base_url: trackingForm.utm_base_url.trim(),
        },
      })
      await load()
      onToast('持续追踪与采集配置已保存')
    } catch (err) {
      onToast(`保存配置失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleRecordBizMetrics = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const latest = metrics[metrics.length - 1]
      const extra: Record<string, unknown> = { ...(latest?.extra_metrics || {}) }
      if (bizForm.customKey.trim() && bizForm.customVal.trim()) {
        extra[`biz_${bizForm.customKey.trim()}`] = Number(bizForm.customVal) || bizForm.customVal.trim()
      }
      await api.recordMetric(slug, {
        stars: latest?.stars || 0,
        forks: latest?.forks || 0,
        open_issues: latest?.open_issues || 0,
        open_prs: latest?.open_prs || 0,
        license_spdx: latest?.license_spdx || '',
        site_ok: latest?.site_ok ?? true,
        site_latency_ms: latest?.site_latency_ms || 0,
        registered_users: bizForm.registered_users.trim()
          ? Number(bizForm.registered_users) || 0
          : latest?.registered_users || 0,
        new_users_24h: latest?.new_users_24h || 0,
        new_users_7d: latest?.new_users_7d || 0,
        wau: bizForm.wau.trim() ? Number(bizForm.wau) || 0 : latest?.wau || 0,
        dau: bizForm.dau.trim() ? Number(bizForm.dau) || 0 : latest?.dau || 0,
        activated_users: bizForm.activated_users.trim()
          ? Number(bizForm.activated_users) || 0
          : latest?.activated_users || 0,
        paid_users: bizForm.paid_users.trim() ? Number(bizForm.paid_users) || 0 : latest?.paid_users || 0,
        core_actions_7d: latest?.core_actions_7d || 0,
        event_note: bizForm.event_note.trim(),
        extra_metrics: extra,
      })
      setShowBizMetricModal(false)
      setBizForm({
        event_note: '',
        registered_users: '',
        wau: '',
        dau: '',
        activated_users: '',
        paid_users: '',
        customKey: '',
        customVal: '',
      })
      await load()
      onGlobalChange()
      onToast('已录入最新业务指标快照')
    } catch (err) {
      onToast(`录入失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleToggleProjectNotify = async () => {
    if (!project) return
    setBusy(true)
    try {
      const updated = await api.updateProject(slug, { notify_enabled: !project.notify_enabled })
      setProject(updated)
      onToast(updated.notify_enabled ? `已开启 ${project.name} 通知` : `已静音 ${project.name} 通知`)
    } catch (err) {
      onToast(`切换失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const buildOptimizeLoopPrompt = () => {
    const repoHint = project?.local_path || project?.repo || slug
    const focusLine = runFocus.trim() || '自动识别当前最高价值的转化漏斗 / 体验 / 稳定性优化点'
    return [
      `请对项目 ${project?.name || slug}（仓库：${repoHint}）执行一轮端到端的「诊断 → 选点 → 隔离分支实现 → 强验收 → 提 PR」优化闭环：`,
      `- 优化焦点：${focusLine}`,
      '- 自主级别：Tier 1 直接从主分支切 auto/<slug> 分支实现、跑通目录检查/构建/测试并提 PR；Tier 2 重大改动先出方案提案等待审批。',
      '- 严禁直推主分支；完成后同步更新项目账本并汇报 PR 链接与验收结果。',
    ].join('\n')
  }

  const handleCopyLoopPrompt = async () => {
    try {
      await navigator.clipboard.writeText(buildOptimizeLoopPrompt())
      onToast('已复制项目优化提示词，可直接粘贴到对话运行')
    } catch {
      onToast('复制失败，请检查浏览器剪贴板权限')
    }
  }

  const handleTriggerRun = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const act = await api.triggerProjectRun(slug, { mode: runMode, focus: runFocus.trim() })
      setShowRunModal(false)
      setRunFocus('')
      await load()
      setTab('approvals')
      onToast(`已派发「${act.title}」，本机执行器将在 1 分钟内自动认领执行`)
    } catch (err) {
      onToast(`触发失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCreateFeedback = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!newFb.content.trim()) return
    setBusy(true)
    try {
      await api.createFeedback(slug, newFb)
      setNewFb({ category: 'feature_request', source: 'v2ex', content: '', source_url: '' })
      await load()
      onGlobalChange()
      onToast('反馈已入池')
    } catch (err) {
      onToast(`录入失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleFeedbackStatus = async (f: FeedbackEntry, status: FeedbackStatus) => {
    setBusy(true)
    try {
      await api.updateFeedback(slug, f.id, { status })
      await load()
      onGlobalChange()
      onToast(`反馈已更新为「${FEEDBACK_STATUS_BADGE[status].label}」`)
    } catch (err) {
      onToast(`更新失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleDeleteFeedback = async (f: FeedbackEntry) => {
    if (!window.confirm('确认永久删除这条反馈？')) return
    setBusy(true)
    try {
      await api.deleteFeedback(slug, f.id)
      await load()
      onGlobalChange()
      onToast('反馈已删除')
    } catch (err) {
      onToast(`删除失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const openPromoteModal = (f: FeedbackEntry) => {
    setPromoteTarget(f)
    setPromoteForm({
      lane: f.category === 'testimonial' ? 'growth' : 'engineering',
      title: f.content.trim().split('\n')[0].slice(0, 80),
      tier: 1,
      priority: f.category === 'bug' || f.category === 'conversion_blocker' ? 2 : 5,
      dispatch_now: false,
    })
  }

  const handlePromoteFeedback = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!promoteTarget) return
    setBusy(true)
    try {
      const res = await api.promoteFeedback(slug, promoteTarget.id, promoteForm)
      setPromoteTarget(null)
      await load()
      onGlobalChange()
      onToast(
        res.action
          ? `已转为任务 ${res.task.code} 并立即派发本机 Agent 执行`
          : `已转为任务 ${res.task.code} 并加入「${res.task.lane === 'engineering' ? '产品与代码优化' : '推广与发布计划'}」`,
      )
    } catch (err) {
      onToast(`转化失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  if (loading && !project) {
    return <div className="mx-auto max-w-6xl px-4 py-12 text-center text-sm text-slate-400">加载项目看板...</div>
  }

  if (!project) {
    return (
      <div className="mx-auto max-w-6xl space-y-3 px-4 py-12 text-center">
        <p className="text-sm text-slate-500">未找到项目 `{slug}`</p>
        <Link to="/" className="inline-flex items-center gap-1 text-sm font-medium text-indigo-600 hover:underline">
          <ArrowLeft className="h-4 w-4" /> 返回项目列表
        </Link>
      </div>
    )
  }

  const engTasks = tasks.filter((t) => t.lane === 'engineering')
  const growthTasks = tasks.filter((t) => t.lane === 'growth')
  const pendingActions = actions.filter((a) => a.status === 'pending')
  const activePostsCount = posts.filter((p) => p.tracking_status === 'active').length
  const openFeedbackCount = feedback.filter((f) => f.status === 'open').length
  const visibleFeedback = fbFilter === 'all' ? feedback : feedback.filter((f) => f.status === fbFilter)

  const renderTaskCard = (t: TaskItem, isArchived: boolean) => {
    const staleDays = t.status === 'pending' ? getStaleDays(t.updated_at) : 0
    return (
      <div
        key={t.id}
        className={`rounded-xl border p-3 ${
          isArchived ? 'border-slate-100 bg-slate-50/40 opacity-80' : 'border-slate-100 bg-slate-50/70'
        }`}
      >
        <div className="flex items-start justify-between gap-2">
          <div className="text-xs font-semibold text-slate-800">
            <span className="mr-1.5 rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[11px]">{t.code}</span>
            {t.title}
          </div>
          <span
            className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
              STATUS_STYLE[t.status] || 'bg-slate-100 text-slate-600'
            }`}
          >
            {formatTaskStatus(t.status)}
          </span>
        </div>
        {t.rationale && <p className="mt-1.5 whitespace-pre-line text-xs text-slate-500">{t.rationale}</p>}
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
          <span className="text-slate-400">
            {t.tier === 1 ? '自动执行' : '需先确认'} · P{t.priority}
          </span>
          {staleDays >= 14 && (
            <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] text-amber-700">滞留 {staleDays} 天</span>
          )}
          {t.pr_url && (
            <a href={t.pr_url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline">
              查看 PR ↗
            </a>
          )}
          <div className="ml-auto flex flex-wrap items-center gap-1">
            {!isArchived ? (
              <>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleRunTaskNow(t)}
                  className="inline-flex items-center gap-0.5 rounded-md bg-indigo-600 px-2 py-0.5 font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                  title="直接派发给本机 Agent 执行"
                >
                  <Play className="h-3 w-3" /> 执行
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleSendApprovalCard(t)}
                  className="rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700 hover:bg-indigo-100"
                  title="推送确认卡片到飞书"
                >
                  发飞书确认
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleQuickTaskStatus(t, 'done', `已将 ${t.code} 标为完成并归档`)}
                  className="inline-flex items-center gap-0.5 rounded-md border border-emerald-200 bg-emerald-50 px-1.5 py-0.5 text-emerald-700 hover:bg-emerald-100"
                  title="标记完成并归档"
                >
                  <Check className="h-3 w-3" /> 完成
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleQuickTaskStatus(t, 'deferred', `已将 ${t.code} 暂缓归档`)}
                  className="inline-flex items-center gap-0.5 rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-slate-600 hover:bg-slate-100"
                  title="暂缓移入归档区"
                >
                  <PauseCircle className="h-3 w-3" /> 暂缓
                </button>
              </>
            ) : (
              <button
                type="button"
                disabled={busy}
                onClick={() => handleQuickTaskStatus(t, 'pending', `已将 ${t.code} 移回进行中`)}
                className="inline-flex items-center gap-0.5 rounded-md border border-slate-200 bg-white px-2 py-0.5 text-slate-700 hover:bg-slate-100"
              >
                <RotateCcw className="h-3 w-3" /> 移回进行中
              </button>
            )}
            <button
              type="button"
              disabled={busy}
              onClick={() => setEditTask({ ...t })}
              className="rounded-md border border-slate-200 bg-white p-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
              title="编辑任务"
            >
              <Pencil className="h-3 w-3" />
            </button>
            <button
              type="button"
              disabled={busy}
              onClick={() => handleDeleteTask(t)}
              className="rounded-md border border-rose-100 bg-white p-1 text-rose-500 hover:bg-rose-50"
              title="删除任务"
            >
              <Trash2 className="h-3 w-3" />
            </button>
          </div>
        </div>
      </div>
    )
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5 px-4 py-5">
      {/* Compact Unified Detail Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4">
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-2">
            <Link
              to="/"
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900"
            >
              <ArrowLeft className="h-3.5 w-3.5" />
              项目列表
            </Link>
            <h1 className="text-lg font-bold tracking-tight">{project.name}</h1>
            <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700">
              {formatAutonomy(project.autonomy_mode)}
            </span>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">
              {formatPhase(project.phase)}
            </span>
          </div>
          <div className="mt-1.5 flex flex-wrap items-center gap-3 text-xs text-slate-500">
            <a
              href={`https://github.com/${project.repo}`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 font-mono hover:text-indigo-600"
            >
              {project.repo} <ExternalLink className="h-3 w-3" />
            </a>
            {project.homepage_url && (
              <a
                href={project.homepage_url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1 hover:text-indigo-600"
              >
                <Globe className="h-3 w-3" />
                {project.homepage_url}
              </a>
            )}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={handleToggleProjectNotify}
            className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition disabled:opacity-50 ${
              project.notify_enabled
                ? 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                : 'border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100'
            }`}
            title="切换该项目的推送通知开关"
          >
            {project.notify_enabled ? <Bell className="h-3.5 w-3.5" /> : <BellOff className="h-3.5 w-3.5" />}
            {project.notify_enabled ? '通知开启' : '已静音'}
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={handleCollect}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${busy ? 'animate-spin' : ''}`} />
            采集指标
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => setShowRunModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            <Play className="h-3.5 w-3.5" />
            运行 Agent
          </button>
          <button
            type="button"
            onClick={() => setShowNewTask(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
          >
            <Plus className="h-3.5 w-3.5" />
            新建任务
          </button>
        </div>
      </div>

      {/* KPI Strip: First-Party Product Metrics + Growth Engine Status */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>注册用户</span>
            <Users className="h-3.5 w-3.5 text-indigo-600" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold">{project.latest_registered_users}</span>
            {project.latest_new_users_7d > 0 && (
              <span className="text-xs font-medium text-emerald-600">+{project.latest_new_users_7d} /7d</span>
            )}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>7日活跃 / 激活</span>
            <Activity className="h-3.5 w-3.5 text-sky-600" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold">{project.latest_wau}</span>
            {project.latest_activated_users > 0 && (
              <span className="text-xs text-slate-400">激活 {project.latest_activated_users}</span>
            )}
          </div>
        </div>
        <button
          type="button"
          onClick={() => setTab('experiments')}
          className="rounded-xl border border-slate-200 bg-white p-3.5 text-left transition hover:border-indigo-300"
        >
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>增长实验</span>
            <FlaskConical className="h-3.5 w-3.5 text-indigo-600" />
          </div>
          <div className="mt-1.5 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold">{project.running_experiments_count}</span>
            {experiments.filter((e) => e.status === 'proposed').length > 0 ? (
              <span className="text-xs font-medium text-indigo-600">
                {experiments.filter((e) => e.status === 'proposed').length} 待审核
              </span>
            ) : project.playbook_count > 0 ? (
              <span className="text-xs text-slate-400">{project.playbook_count} 策略</span>
            ) : null}
          </div>
        </button>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>{project.latest_paid_users > 0 ? '付费用户' : 'GitHub Stars'}</span>
            {project.latest_paid_users > 0 ? (
              <CreditCard className="h-3.5 w-3.5 text-emerald-600" />
            ) : (
              <Star className="h-3.5 w-3.5 text-amber-500" />
            )}
          </div>
          <div className="mt-1.5 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold">
              {project.latest_paid_users > 0 ? project.latest_paid_users : project.latest_stars}
            </span>
            {project.latest_paid_users > 0 && project.latest_stars > 0 && (
              <span className="text-xs text-slate-400">★ {project.latest_stars}</span>
            )}
          </div>
        </div>
        {(() => {
          const proposedExpsCount = experiments.filter((e) => e.status === 'proposed').length
          const totalReviewCount = pendingActions.length + proposedExpsCount
          return (
            <button
              type="button"
              onClick={() => setTab(proposedExpsCount > 0 && pendingActions.length === 0 ? 'experiments' : 'approvals')}
              className="rounded-xl border border-slate-200 bg-white p-3.5 text-left transition hover:border-amber-300"
            >
              <div className="flex items-center justify-between text-xs text-slate-500">
                <span>待审核 / 确认</span>
                <Bell className="h-3.5 w-3.5 text-amber-600" />
              </div>
              <div className="mt-1.5 flex items-baseline gap-1.5">
                <span className="text-2xl font-bold">{totalReviewCount}</span>
                {proposedExpsCount > 0 && (
                  <span className="text-xs font-medium text-indigo-600">含 {proposedExpsCount} 策略</span>
                )}
              </div>
            </button>
          )
        })()}
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>官网状态</span>
            <Zap className="h-3.5 w-3.5 text-emerald-600" />
          </div>
          <div className="mt-1.5 text-lg font-bold">
            {project.latest_site_ok === null ? '未检测' : project.latest_site_ok ? '200 正常' : '异常'}
          </div>
        </div>
      </div>

      {/* Detail Tabs */}
      {(() => {
        const proposedExpsCount = experiments.filter((e) => e.status === 'proposed').length
        const expTabLabel =
          proposedExpsCount > 0
            ? project.running_experiments_count > 0
              ? `增长实验与策略 (${project.running_experiments_count} 运行 · ${proposedExpsCount} 待审)`
              : `增长实验与策略 (${proposedExpsCount} 待审核)`
            : `增长实验与策略 (${project.running_experiments_count})`
        return (
          <div className="flex gap-1 overflow-x-auto border-b border-slate-200">
            {(
              [
                ['board', '概览与任务'],
                ['experiments', expTabLabel],
                ['channels', `推广渠道 (${channels.length})`],
                ['posts', `发帖效果 (${activePostsCount})`],
                ['approvals', `确认与执行 (${pendingActions.length})`],
                ['feedback', `用户反馈 (${openFeedbackCount} 待处理)`],
                ['facts', '产品资料与设置'],
              ] as [TabKey, string][]
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => setTab(k)}
                className={`whitespace-nowrap border-b-2 px-3.5 py-2 text-xs font-medium transition ${
                  tab === k
                    ? 'border-indigo-600 text-indigo-600'
                    : k === 'experiments' && proposedExpsCount > 0
                      ? 'border-transparent font-semibold text-indigo-600 hover:text-indigo-700'
                      : 'border-transparent text-slate-500 hover:text-slate-800'
                }`}
              >
                {label}
              </button>
            ))}
          </div>
        )
      })()}

      {/* Tab 1: Overview + Task Columns */}
      {tab === 'board' && (
        <div className="space-y-4">
          {experiments.filter((e) => e.status === 'proposed').length > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-indigo-200 bg-indigo-50/70 px-4 py-3 text-xs text-indigo-900">
              <div className="flex items-center gap-2">
                <FlaskConical className="h-4 w-4 shrink-0 text-indigo-600" />
                <span>
                  策略官已规划{' '}
                  <strong>{experiments.filter((e) => e.status === 'proposed').length} 条待审核增长实验方案</strong>
                  ，可直接修改微调、驳回或一键批准启动。
                </span>
              </div>
              <button
                type="button"
                onClick={() => setTab('experiments')}
                className="shrink-0 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
              >
                去审核修改 →
              </button>
            </div>
          )}
          <div className="rounded-2xl border border-slate-200 bg-white p-4">
            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className="text-xs font-semibold text-slate-700">增长趋势与核心数据</span>
                <span className="rounded-full bg-indigo-50 px-2 py-0.5 text-[11px] text-indigo-700">
                  北极星：{formatMetricKey(project.north_star_metric)}
                </span>
                {project.product_db_connected && (
                  <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] text-emerald-700">
                    已直连业务只读库
                  </span>
                )}
              </div>
              <button
                type="button"
                onClick={() => setShowBizMetricModal(true)}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50"
              >
                <Plus className="h-3 w-3" /> 补录业务指标
              </button>
            </div>
            <MetricChart key={project.slug} data={metrics} defaultMetric={project.north_star_metric} />
          </div>
          <div className="grid gap-4 md:grid-cols-2">
            {[
              {
                title: '产品与代码优化',
                items: engTasks,
                icon: GitPullRequest,
                showArchived: showArchivedEng,
                setShowArchived: setShowArchivedEng,
              },
              {
                title: '推广与发布计划',
                items: growthTasks,
                icon: Send,
                showArchived: showArchivedGrowth,
                setShowArchived: setShowArchivedGrowth,
              },
            ].map(({ title, items, icon: LaneIcon, showArchived, setShowArchived }) => {
              const activeItems = items.filter((t) => !ARCHIVED_TASK_STATUSES.has(t.status))
              const archivedItems = items.filter((t) => ARCHIVED_TASK_STATUSES.has(t.status))
              return (
                <div key={title} className="rounded-2xl border border-slate-200 bg-white p-4">
                  <div className="mb-3 flex items-center justify-between">
                    <h2 className="flex items-center gap-1.5 text-sm font-semibold">
                      <LaneIcon className="h-4 w-4 text-indigo-600" />
                      {title}
                    </h2>
                    <span className="text-xs text-slate-400">
                      进行中 {activeItems.length} · 已归档 {archivedItems.length}
                    </span>
                  </div>
                  <div className="space-y-2.5">
                    {activeItems.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-slate-200 p-4 text-center text-xs text-slate-400">
                        当前无进行中任务
                      </div>
                    ) : (
                      activeItems.map((t) => renderTaskCard(t, false))
                    )}
                  </div>

                  {archivedItems.length > 0 && (
                    <div className="mt-3 border-t border-slate-100 pt-2.5">
                      <button
                        type="button"
                        onClick={() => setShowArchived((v) => !v)}
                        className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-800"
                      >
                        <Archive className="h-3.5 w-3.5" />
                        已归档（已完成 / 已暂缓 / 已关闭 · {archivedItems.length}）
                        {showArchived ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
                      </button>
                      {showArchived && (
                        <div className="mt-2.5 space-y-2">
                          {archivedItems.map((t) => renderTaskCard(t, true))}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}

      {/* Tab: Multi-Agent Growth Experiments & Strategy Playbook */}
      {tab === 'experiments' && (
        <ExperimentsPanel
          key={project.slug}
          slug={slug}
          northStarMetric={project.north_star_metric || 'registered_users'}
          currentNorthStarValue={
            project.north_star_metric === 'new_users_7d'
              ? project.latest_new_users_7d
              : project.north_star_metric === 'wau'
                ? project.latest_wau
                : project.north_star_metric === 'activated_users'
                  ? project.latest_activated_users
                  : project.north_star_metric === 'paid_users'
                    ? project.latest_paid_users
                    : project.north_star_metric === 'stars'
                      ? project.latest_stars
                      : project.latest_registered_users
          }
          experiments={experiments}
          memories={memories}
          bottlenecks={bottlenecks}
          busy={busy}
          setBusy={setBusy}
          onReload={load}
          onToast={onToast}
        />
      )}

      {/* Tab 2: Posts Content Tracking */}
      {tab === 'posts' && (
        <PostsTrackingPanel
          key={project.slug}
          slug={slug}
          homepageUrl={String(project.tracking_config?.utm_base_url || project.homepage_url || '')}
          channels={channels}
          posts={posts}
          busy={busy}
          setBusy={setBusy}
          onReload={load}
          onToast={onToast}
        />
      )}

      {/* Tab 3: Approvals & Execution Logs */}
      {tab === 'approvals' && (
        <div className="space-y-3">
          {actions.length === 0 ? (
            <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-400">
              暂无确认或执行记录
            </div>
          ) : (
            actions.map((a) => (
              <div key={a.action_id} className="rounded-2xl border border-slate-200 bg-white p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                        a.status === 'pending' ? 'bg-amber-100 text-amber-800' : 'bg-emerald-100 text-emerald-800'
                      }`}
                    >
                      {a.status === 'pending' ? '待确认' : '已处理'}
                    </span>
                    <h3 className="text-sm font-semibold">{a.title}</h3>
                  </div>
                  <span className="font-mono text-[11px] text-slate-400">{a.action_id}</span>
                </div>
                {a.summary && <p className="mt-2 text-xs text-slate-600">{a.summary}</p>}
                {a.status === 'pending' ? (
                  <div className="mt-3 flex flex-wrap gap-2">
                    {(a.buttons.length > 0
                      ? a.buttons
                      : [
                          { label: '同意执行', choice: 'approve', type: 'primary' as const },
                          { label: '暂缓', choice: 'defer', type: 'danger' as const },
                        ]
                    ).map((b) => (
                      <button
                        key={b.choice}
                        type="button"
                        disabled={busy}
                        onClick={() => handleResolveAction(a, b.choice, b.label)}
                        className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                          b.type === 'primary'
                            ? 'bg-indigo-600 text-white hover:bg-indigo-700'
                            : b.type === 'danger'
                              ? 'border border-rose-200 bg-rose-50 text-rose-700 hover:bg-rose-100'
                              : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                        }`}
                      >
                        {b.label}
                      </button>
                    ))}
                  </div>
                ) : (
                  <div className="mt-3 space-y-2">
                    <div className="flex flex-wrap items-center gap-2.5 text-xs text-emerald-700">
                      <CheckCircle2 className="h-4 w-4 shrink-0" />
                      <span>决定：{a.choice_label || a.choice}</span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          (DISPATCH_BADGE[a.dispatch_status] || DISPATCH_BADGE.none).cls
                        }`}
                      >
                        {(DISPATCH_BADGE[a.dispatch_status] || DISPATCH_BADGE.none).label}
                        {a.dispatch_status === 'running' && a.dispatch_runner ? ` (${a.dispatch_runner})` : ''}
                      </span>
                      <span className="text-slate-400">来源：{formatResolvedVia(a.resolved_via)}</span>
                      {a.resolved_at && <span className="text-slate-400">{new Date(a.resolved_at).toLocaleString()}</span>}
                      {a.dispatch_status !== 'queued' &&
                        a.dispatch_status !== 'running' &&
                        !['defer', 'reject', 'skip', 'pause', 'cancel'].includes(a.choice) && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleRequeueAction(a)}
                            className="ml-auto rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                          >
                            重试执行
                          </button>
                        )}
                    </div>
                    {(a.execution_result || a.execution_url) && (
                      <div className="rounded-lg border border-slate-100 bg-slate-50 px-3 py-2 text-xs text-slate-600">
                        {a.execution_result && <p className="whitespace-pre-wrap">{a.execution_result}</p>}
                        {a.execution_url && (
                          <a
                            href={a.execution_url}
                            target="_blank"
                            rel="noreferrer"
                            className="mt-1 inline-flex items-center gap-1 font-medium text-indigo-600 hover:underline"
                          >
                            查看执行产出 <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </div>
                    )}
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      )}

      {/* Tab 4: Distribution Channels */}
      {tab === 'channels' && (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-indigo-100 bg-indigo-50/50 px-3.5 py-2.5 text-xs text-indigo-900">
            <span>
              点「派发发布」由 Agent 自动发文并回填帖子链接、自动开启防刷屏间隔与 7 天效果追踪；仅当你自己在外部手动发帖时，才需要点「手动补录」。
            </span>
            <button
              type="button"
              onClick={() => setShowNewChannel(true)}
              className="inline-flex shrink-0 items-center gap-1 rounded-lg bg-white px-2.5 py-1 text-xs font-medium text-indigo-700 border border-indigo-200 hover:bg-indigo-50"
            >
              <Plus className="h-3.5 w-3.5" /> 新增渠道
            </button>
          </div>
          <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
            <table className="w-full min-w-[680px] text-left text-xs">
              <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                <tr>
                  <th className="px-4 py-2.5 font-medium">推广平台</th>
                  <th className="px-4 py-2.5 font-medium">防刷屏间隔</th>
                  <th className="px-4 py-2.5 font-medium">当前状态</th>
                  <th className="px-4 py-2.5 font-medium">最近发布</th>
                  <th className="px-4 py-2.5 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {channels.map((c) => (
                  <tr key={c.id} className="hover:bg-slate-50/60">
                    <td className="px-4 py-2.5">
                      <div className="flex items-center gap-1.5 font-medium text-slate-800">
                        <span>{c.label}</span>
                        {c.url && (
                          <a
                            href={c.url}
                            target="_blank"
                            rel="noreferrer"
                            className="text-slate-400 hover:text-indigo-600"
                            title="打开平台主页"
                          >
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </div>
                      <div className="text-[11px] text-slate-400">
                        {formatChannelMode(c.mode)}
                        {c.notes ? ` · ${c.notes}` : ''}
                      </div>
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">{c.cooldown_days} 天</td>
                    <td className="px-4 py-2.5">
                      {c.is_eligible ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700">
                          <Zap className="h-3 w-3" />可发布
                        </span>
                      ) : c.cooldown_remaining_days > 0 ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 font-medium text-amber-700">
                          <Clock className="h-3 w-3" />间隔中 · 剩 {c.cooldown_remaining_days} 天
                        </span>
                      ) : (
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">
                          {formatChannelStatus(c.status)}
                        </span>
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-slate-500">
                      {c.last_post_url ? (
                        <a href={c.last_post_url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline">
                          查看帖子 ↗
                        </a>
                      ) : (
                        '未发布'
                      )}
                    </td>
                    <td className="px-4 py-2.5 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {c.is_eligible && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleDispatchChannel(c)}
                            className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                            title="派发给 Agent 自动撰写/适配文案并发布，成功后自动回填链接"
                          >
                            <Send className="h-3 w-3" /> 派发发布
                          </button>
                        )}
                        {c.status !== 'ready' && (
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleSetChannelStatus(c, 'ready', '')}
                            className="rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 font-medium text-emerald-700 hover:bg-emerald-100 disabled:opacity-50"
                            title="账号或前提就绪后，恢复为可发布状态"
                          >
                            恢复可用
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => setPublishTarget(c)}
                          className="rounded-md border border-slate-200 px-2 py-1 text-slate-500 hover:bg-slate-100 hover:text-slate-800"
                          title="仅用于手动补录你在外部自己发的帖子链接"
                        >
                          手动补录
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* Tab 5: Feedback Pool */}
      {tab === 'feedback' && (
        <div className="space-y-4">
          <form
            onSubmit={handleCreateFeedback}
            className="grid gap-2 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-[140px_110px_1fr_180px_auto]"
          >
            <select
              value={newFb.category}
              onChange={(e) => setNewFb({ ...newFb, category: e.target.value as FeedbackEntry['category'] })}
              className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            >
              <option value="feature_request">功能需求</option>
              <option value="conversion_blocker">转化卡点</option>
              <option value="bug">缺陷 Bug</option>
              <option value="testimonial">用户好评</option>
            </select>
            <input
              value={newFb.source}
              onChange={(e) => setNewFb({ ...newFb, source: e.target.value })}
              placeholder="来源如 v2ex"
              className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              value={newFb.content}
              onChange={(e) => setNewFb({ ...newFb, content: e.target.value })}
              placeholder="录入用户吐槽、建议或好评素材..."
              className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              value={newFb.source_url}
              onChange={(e) => setNewFb({ ...newFb, source_url: e.target.value })}
              placeholder="原帖链接（可选）"
              className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <button
              type="submit"
              disabled={busy}
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
            >
              录入
            </button>
          </form>

          {/* Status Filter Pills */}
          <div className="flex flex-wrap gap-1.5 text-xs">
            {(
              [
                ['open', `待处理 (${feedback.filter((x) => x.status === 'open').length})`],
                ['triaged', `已转任务 (${feedback.filter((x) => x.status === 'triaged').length})`],
                ['resolved', `已解决 (${feedback.filter((x) => x.status === 'resolved').length})`],
                ['ignored', `已忽略 (${feedback.filter((x) => x.status === 'ignored').length})`],
                ['all', `全部 (${feedback.length})`],
              ] as [FeedbackFilter, string][]
            ).map(([k, label]) => (
              <button
                key={k}
                type="button"
                onClick={() => setFbFilter(k)}
                className={`rounded-full px-3 py-1 font-medium transition ${
                  fbFilter === k
                    ? 'bg-slate-900 text-white'
                    : 'border border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          <div className="space-y-2">
            {visibleFeedback.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-200 bg-white p-8 text-center text-sm text-slate-400">
                当前分组暂无反馈
              </div>
            ) : (
              visibleFeedback.map((f) => {
                const stBadge = FEEDBACK_STATUS_BADGE[f.status] || FEEDBACK_STATUS_BADGE.open
                return (
                  <div
                    key={f.id}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-3.5 text-xs"
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <MessageSquare className="h-3.5 w-3.5 shrink-0 text-indigo-500" />
                        <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] font-medium text-slate-700">
                          {formatFeedbackCategory(f.category)}
                        </span>
                        <span className={`rounded-full px-2 py-0.5 text-[10px] font-medium ${stBadge.cls}`}>
                          {stBadge.label}
                        </span>
                        {f.linked_task_code && (
                          <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-indigo-700">
                            → {f.linked_task_code}
                          </span>
                        )}
                        <span className="text-slate-400">来源：{f.source}</span>
                        {f.source_url && (
                          <a
                            href={f.source_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-0.5 text-indigo-600 hover:underline"
                          >
                            原链接 <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </div>
                      <p className="text-slate-700">{f.content}</p>
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {f.status !== 'resolved' && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => openPromoteModal(f)}
                          className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2.5 py-1 font-medium text-indigo-700 hover:bg-indigo-100"
                        >
                          <ArrowRightCircle className="h-3.5 w-3.5" /> 转为待办
                        </button>
                      )}
                      {f.status !== 'resolved' && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleFeedbackStatus(f, 'resolved')}
                          className="inline-flex items-center gap-1 rounded-md border border-emerald-200 bg-emerald-50 px-2 py-1 text-emerald-700 hover:bg-emerald-100"
                        >
                          <Check className="h-3 w-3" /> 已解决
                        </button>
                      )}
                      {f.status !== 'ignored' && f.status !== 'resolved' && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleFeedbackStatus(f, 'ignored')}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-slate-600 hover:bg-slate-50"
                        >
                          <EyeOff className="h-3 w-3" /> 忽略
                        </button>
                      )}
                      {(f.status === 'resolved' || f.status === 'ignored') && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleFeedbackStatus(f, 'open')}
                          className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-white px-2 py-1 text-slate-600 hover:bg-slate-50"
                        >
                          <RotateCcw className="h-3 w-3" /> 恢复
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleDeleteFeedback(f)}
                        className="rounded-md border border-rose-100 p-1 text-rose-500 hover:bg-rose-50"
                        title="删除反馈"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  </div>
                )
              })
            )}
          </div>
        </div>
      )}

      {/* Tab 6: Facts & Tracking Config */}
      {tab === 'facts' && (
        <div className="space-y-4">
          <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <FileText className="h-4 w-4 text-indigo-600" />
                产品资料库（确保对外文案准确不夸大）
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={handleSaveFacts}
                className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
              >
                保存资料
              </button>
            </div>
            <textarea
              value={factsDraft}
              onChange={(e) => setFactsDraft(e.target.value)}
              rows={14}
              className="w-full rounded-xl border border-slate-200 bg-slate-50 p-3 font-mono text-base leading-relaxed focus:border-indigo-500 focus:bg-white focus:outline-none sm:text-sm"
            />
          </div>

          <form
            onSubmit={handleSaveTrackingConfig}
            className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4"
          >
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2 text-sm font-semibold">
                <Settings2 className="h-4 w-4 text-indigo-600" />
                自动监控与数据统计设置
              </div>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
              >
                保存设置
              </button>
            </div>
            <label className="flex items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={trackingForm.auto_collect_enabled}
                onChange={(e) => setTrackingForm({ ...trackingForm, auto_collect_enabled: e.target.checked })}
              />
              开启定时自动更新（每 6 小时同步 GitHub 流量/Release/SSL/PR 状态，每小时自动刷新活跃帖子数据）
            </label>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block font-medium">项目北极星指标（默认主趋势图与实验绑定目标）</span>
                <select
                  value={trackingForm.north_star_metric}
                  onChange={(e) => setTrackingForm({ ...trackingForm, north_star_metric: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
                >
                  <option value="registered_users">总注册用户</option>
                  <option value="wau">7日活跃 (WAU)</option>
                  <option value="activated_users">已激活用户</option>
                  <option value="paid_users">付费 / Pro 用户</option>
                  <option value="stars">GitHub Stars</option>
                </select>
              </label>
              <div className="block text-xs text-slate-600">
                <span className="mb-1 block font-medium">
                  第一方业务库直连{project.product_db_connected ? '（已连通只读库）' : ''}
                </span>
                <div className="inline-flex w-full rounded-lg bg-slate-100 p-0.5 text-xs">
                  {(
                    [
                      ['', '不直连'],
                      ['simmer_pg', 'Simmer 只读库'],
                      ['bbtalk_pg', 'BBTalk 只读库'],
                    ] as const
                  ).map(([val, label]) => (
                    <button
                      key={val || 'none'}
                      type="button"
                      onClick={() => setTrackingForm({ ...trackingForm, product_adapter: val })}
                      className={`flex-1 rounded-md py-1.5 font-medium transition ${
                        trackingForm.product_adapter === val
                          ? 'bg-white text-slate-900 shadow-sm'
                          : 'text-slate-500 hover:text-slate-800'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block font-medium">Docker Hub 镜像名（可选，自动统计 Pulls）</span>
                <input
                  value={trackingForm.docker_hub_repo}
                  onChange={(e) => setTrackingForm({ ...trackingForm, docker_hub_repo: e.target.value })}
                  placeholder="如 cone387/bbtalk"
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
                />
              </label>
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block font-medium">UTM 归因默认落地页（留空则用项目官网）</span>
                <input
                  value={trackingForm.utm_base_url}
                  onChange={(e) => setTrackingForm({ ...trackingForm, utm_base_url: e.target.value })}
                  placeholder="如 https://simmer.cone387.top/"
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
                />
              </label>
            </div>
            <label className="block text-xs text-slate-600">
              <span className="mb-1 block font-medium">自定义业务指标 JSON 接口（可选，如 Simmer 统计端点）</span>
              <input
                value={trackingForm.custom_metrics_url}
                onChange={(e) => setTrackingForm({ ...trackingForm, custom_metrics_url: e.target.value })}
                placeholder="返回扁平 JSON 键值对（如 {uv: 120, signups: 18}）"
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </label>
            <label className="block text-xs text-slate-600">
              <span className="mb-1 block font-medium">额外核心链路探活 URL（每行一个，最多 5 个）</span>
              <textarea
                rows={3}
                value={trackingForm.extra_health_urls_text}
                onChange={(e) => setTrackingForm({ ...trackingForm, extra_health_urls_text: e.target.value })}
                placeholder={'https://simmer.cone387.top/app\nhttps://simmer.cone387.top/auth/config'}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </label>
          </form>
        </div>
      )}

      {/* Modal: New Task */}
      {showNewTask && (
        <ModalFrame title="新建任务" onClose={() => setShowNewTask(false)}>
          <form onSubmit={handleCreateTask} className="space-y-3">
            <div className="inline-flex w-full rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  ['engineering', '产品与代码优化'],
                  ['growth', '推广与发布计划'],
                ] as const
              ).map(([laneKey, label]) => (
                <button
                  key={laneKey}
                  type="button"
                  onClick={() => setNewTask({ ...newTask, lane: laneKey })}
                  className={`flex-1 rounded-md py-1.5 font-medium transition ${
                    newTask.lane === laneKey ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                placeholder="编号如 E5 / G5"
                value={newTask.code}
                onChange={(e) => setNewTask({ ...newTask, code: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
              <input
                type="number"
                min={1}
                max={99}
                value={newTask.priority}
                onChange={(e) => setNewTask({ ...newTask, priority: Number(e.target.value) || 5 })}
                placeholder="优先级 (1 最高)"
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </div>
            <div className="inline-flex w-full rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  [1, '自动执行（直接提 PR/发文）'],
                  [2, '需先确认（先出方案确认）'],
                ] as const
              ).map(([tierVal, label]) => (
                <button
                  key={tierVal}
                  type="button"
                  onClick={() => setNewTask({ ...newTask, tier: tierVal })}
                  className={`flex-1 rounded-md py-1.5 font-medium transition ${
                    newTask.tier === tierVal ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <input
              required
              placeholder="任务标题"
              value={newTask.title}
              onChange={(e) => setNewTask({ ...newTask, title: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              placeholder="关联 PR URL（可选，采集指标时自动同步合并状态）"
              value={newTask.pr_url}
              onChange={(e) => setNewTask({ ...newTask, pr_url: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <textarea
              placeholder="背景 / 理由（可选）"
              rows={3}
              value={newTask.rationale}
              onChange={(e) => setNewTask({ ...newTask, rationale: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewTask(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button type="submit" disabled={busy} className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white">
                创建
              </button>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: Edit Task */}
      {editTask && (
        <ModalFrame title={`编辑任务 · ${editTask.code}`} onClose={() => setEditTask(null)}>
          <form onSubmit={handleSaveEditTask} className="space-y-3">
            <input
              required
              value={editTask.title}
              onChange={(e) => setEditTask({ ...editTask, title: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="grid grid-cols-2 gap-2">
              <select
                value={editTask.status}
                onChange={(e) => setEditTask({ ...editTask, status: e.target.value })}
                className="rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
              >
                {[
                  'pending',
                  'awaiting_approval',
                  'approved',
                  'in_progress',
                  'draft_ready',
                  'pr_opened',
                  'merging',
                  'merged',
                  'done',
                  'deferred',
                  'closed',
                  'backlog',
                ].map((st) => (
                    <option key={st} value={st}>
                      {formatTaskStatus(st)}
                    </option>
                  ),
                )}
              </select>
              <input
                type="number"
                min={1}
                max={99}
                value={editTask.priority}
                onChange={(e) => setEditTask({ ...editTask, priority: Number(e.target.value) || 5 })}
                placeholder="优先级"
                className="rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
              />
            </div>
            <div className="inline-flex w-full rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  [1, '自动执行'],
                  [2, '需先确认'],
                ] as const
              ).map(([tierVal, label]) => (
                <button
                  key={tierVal}
                  type="button"
                  onClick={() => setEditTask({ ...editTask, tier: tierVal })}
                  className={`flex-1 rounded-md py-1.5 font-medium transition ${
                    editTask.tier === tierVal ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <input
              placeholder="关联 PR URL"
              value={editTask.pr_url}
              onChange={(e) => setEditTask({ ...editTask, pr_url: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <textarea
              rows={3}
              placeholder="背景 / 理由"
              value={editTask.rationale}
              onChange={(e) => setEditTask({ ...editTask, rationale: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setEditTask(null)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button type="submit" disabled={busy} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white">
                保存修改
              </button>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: Promote Feedback to Task */}
      {promoteTarget && (
        <ModalFrame title="将反馈转为待办任务" onClose={() => setPromoteTarget(null)}>
          <form onSubmit={handlePromoteFeedback} className="space-y-3">
            <p className="rounded-lg bg-slate-50 p-2.5 text-xs text-slate-600">{promoteTarget.content}</p>
            <div className="inline-flex w-full rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  ['engineering', '产品与代码优化'],
                  ['growth', '推广与发布计划'],
                ] as const
              ).map(([laneKey, label]) => (
                <button
                  key={laneKey}
                  type="button"
                  onClick={() => setPromoteForm({ ...promoteForm, lane: laneKey })}
                  className={`flex-1 rounded-md py-1.5 font-medium transition ${
                    promoteForm.lane === laneKey ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="grid grid-cols-[1fr_96px] gap-2">
              <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs">
                {(
                  [
                    [1, '自动执行'],
                    [2, '需先确认'],
                  ] as const
                ).map(([tierVal, label]) => (
                  <button
                    key={tierVal}
                    type="button"
                    onClick={() => setPromoteForm({ ...promoteForm, tier: tierVal })}
                    className={`flex-1 rounded-md py-1.5 font-medium transition ${
                      promoteForm.tier === tierVal ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <input
                type="number"
                min={1}
                max={99}
                value={promoteForm.priority}
                onChange={(e) => setPromoteForm({ ...promoteForm, priority: Number(e.target.value) || 5 })}
                placeholder="优先级"
                className="rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
              />
            </div>
            <input
              required
              value={promoteForm.title}
              onChange={(e) => setPromoteForm({ ...promoteForm, title: e.target.value })}
              placeholder="任务标题"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <label className="flex items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={promoteForm.dispatch_now}
                onChange={(e) => setPromoteForm({ ...promoteForm, dispatch_now: e.target.checked })}
              />
              转入后立即派发给本机 Agent 执行（1 分钟内认领）
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setPromoteTarget(null)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                确认转化
              </button>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: Record Custom Business Metrics */}
      {showBizMetricModal && (
        <ModalFrame title={`补录业务转化指标 · ${project.name}`} onClose={() => setShowBizMetricModal(false)}>
          <form onSubmit={handleRecordBizMetrics} className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <input
                type="number"
                min={0}
                placeholder="总注册用户（如 28）"
                value={bizForm.registered_users}
                onChange={(e) => setBizForm({ ...bizForm, registered_users: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
              <input
                type="number"
                min={0}
                placeholder="7日活跃（如 15）"
                value={bizForm.wau}
                onChange={(e) => setBizForm({ ...bizForm, wau: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
              <input
                type="number"
                min={0}
                placeholder="日活（如 6）"
                value={bizForm.dau}
                onChange={(e) => setBizForm({ ...bizForm, dau: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
              <input
                type="number"
                min={0}
                placeholder="已激活用户（如 18）"
                value={bizForm.activated_users}
                onChange={(e) => setBizForm({ ...bizForm, activated_users: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
              <input
                type="number"
                min={0}
                placeholder="付费用户（如 5）"
                value={bizForm.paid_users}
                onChange={(e) => setBizForm({ ...bizForm, paid_users: e.target.value })}
                className="col-span-2 rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </div>
            <div className="grid grid-cols-2 gap-2">
              <input
                placeholder="自定义指标名（如 TestFlight人数）"
                value={bizForm.customKey}
                onChange={(e) => setBizForm({ ...bizForm, customKey: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
              <input
                placeholder="数值"
                value={bizForm.customVal}
                onChange={(e) => setBizForm({ ...bizForm, customVal: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </div>
            <input
              placeholder="事件备注（可选，显示在趋势图节点）"
              value={bizForm.event_note}
              onChange={(e) => setBizForm({ ...bizForm, event_note: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowBizMetricModal(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button type="submit" disabled={busy} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white">
                写入快照
              </button>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: Manual Trigger & Copy Prompt */}
      {showRunModal && (
        <ModalFrame
          title={`运行 Agent · ${project.name}`}
          subtitle="提交后 1 分钟内由本机自动认领执行并推送结果"
          maxWidthClass="max-w-lg"
          onClose={() => setShowRunModal(false)}
        >
          <form onSubmit={handleTriggerRun} className="space-y-4">
            <div className="grid grid-cols-2 gap-2">
              {(
                [
                  ['strategist', '策略与实验官', '裁决到期实验、更新有效打法与避坑库，立项下轮实验'],
                  ['analyst', '指标与归因分析', '采一手注册/活跃/发帖数据，定位最大漏斗短板'],
                  ['content', '多策略内容分发', '按实验流派与有效打法生产差异化内容并推进分发'],
                  ['cro', '漏斗工程优化', '针对数据证明漏水的注册/激活卡点切分支提 PR'],
                  ['community', '互动与口碑运营', '追踪评论与反馈、起草回复并聚类高频痛点'],
                  ['optimize_loop', '一键产品优化', '全链路盘点痛点 → 选最高 ROI → 改代码提 PR'],
                ] as const
              ).map(([modeKey, label, desc]) => (
                <button
                  key={modeKey}
                  type="button"
                  onClick={() => setRunMode(modeKey)}
                  className={`rounded-xl border p-3 text-left transition ${
                    runMode === modeKey
                      ? 'border-indigo-500 bg-indigo-50/70 ring-1 ring-indigo-500'
                      : 'border-slate-200 hover:border-slate-300 hover:bg-slate-50'
                  }`}
                >
                  <div className="text-xs font-semibold text-slate-900">{label}</div>
                  <div className="mt-0.5 text-[11px] text-slate-500">{desc}</div>
                </button>
              ))}
            </div>

            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                自定义焦点 / 补充指令（可选，留空由 Agent 自主判断最高 ROI）
              </label>
              <textarea
                rows={3}
                placeholder="例如：优先排查官网转化漏斗 / 针对注册低激活做新手引导优化..."
                value={runFocus}
                onChange={(e) => setRunFocus(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-base focus:border-indigo-500 focus:outline-none sm:text-xs"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <button
                type="button"
                onClick={handleCopyLoopPrompt}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
              >
                <Copy className="h-3.5 w-3.5" />
                复制优化提示词
              </button>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setShowRunModal(false)}
                  className="rounded-lg border border-slate-200 px-3.5 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50"
                >
                  取消
                </button>
                <button
                  type="submit"
                  disabled={busy}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  <Play className="h-3.5 w-3.5" />
                  立即派发执行
                </button>
              </div>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: New Channel */}
      {showNewChannel && (
        <ModalFrame title="新增推广渠道" onClose={() => setShowNewChannel(false)}>
          <form onSubmit={handleCreateChannel} className="space-y-3">
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                placeholder="标识如 zhihu / douyin"
                value={newChannel.channel_key}
                onChange={(e) => setNewChannel({ ...newChannel, channel_key: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
              <input
                type="number"
                min={1}
                max={365}
                value={newChannel.cooldown_days}
                onChange={(e) => setNewChannel({ ...newChannel, cooldown_days: Number(e.target.value) || 14 })}
                placeholder="防刷屏天数"
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </div>
            <input
              required
              placeholder="渠道名称（如 知乎专栏与问答）"
              value={newChannel.label}
              onChange={(e) => setNewChannel({ ...newChannel, label: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              placeholder="发布入口 URL（可选，如 https://zhuanlan.zhihu.com/write）"
              value={newChannel.url}
              onChange={(e) => setNewChannel({ ...newChannel, url: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="inline-flex w-full rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  ['autonomous_browser_with_handoff', '浏览器自动'],
                  ['autonomous_github_api', 'GitHub 提交'],
                  ['manual', '手动发布'],
                ] as const
              ).map(([modeVal, label]) => (
                <button
                  key={modeVal}
                  type="button"
                  onClick={() => setNewChannel({ ...newChannel, mode: modeVal })}
                  className={`flex-1 rounded-md py-1.5 font-medium transition ${
                    newChannel.mode === modeVal ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewChannel(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                添加渠道
              </button>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: Manual Backfill Channel Post */}
      {publishTarget && (
        <ModalFrame title={`手动补录发帖记录 · ${publishTarget.label}`} onClose={() => setPublishTarget(null)}>
          <form onSubmit={handleMarkPublished} className="space-y-3">
            <p className="rounded-lg bg-slate-50 p-2.5 text-[11px] text-slate-600">
              仅用于补录你自己在外部手动发布的帖子；由 Agent 点击「派发发布」完成的帖子会自动回填链接并开启追踪，无需手填。
            </p>
            {(() => {
              const utmBase = String(project.tracking_config?.utm_base_url || project.homepage_url || '')
              const utm = buildClientUtmUrl(utmBase, publishTarget.channel_key, slug)
              if (!utm) return null
              return (
                <div className="rounded-lg border border-indigo-100 bg-indigo-50/60 p-2.5 text-[11px]">
                  <div className="flex items-center justify-between text-indigo-800">
                    <span className="font-medium">推荐带来源追踪参数（UTM）的官网链接：</span>
                    <button
                      type="button"
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(utm)
                          onToast('已复制追踪链接')
                        } catch {
                          onToast('复制失败，请手动选中复制')
                        }
                      }}
                      className="inline-flex items-center gap-1 font-medium text-indigo-600 hover:underline"
                    >
                      <Copy className="h-3 w-3" /> 复制
                    </button>
                  </div>
                  <div className="mt-1 truncate font-mono text-indigo-700">{utm}</div>
                </div>
              )
            })()}
            <input
              placeholder="帖子标题（便于在发帖效果列表辨认）"
              value={publishTitle}
              onChange={(e) => setPublishTitle(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              required
              type="url"
              placeholder="帖子 URL（如 https://www.bilibili.com/video/...）"
              value={publishUrl}
              onChange={(e) => setPublishUrl(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="grid grid-cols-[1fr_110px] gap-2">
              <input
                placeholder="备注（显示在趋势图节点）"
                value={publishNote}
                onChange={(e) => setPublishNote(e.target.value)}
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
              <input
                type="number"
                min={1}
                max={90}
                value={publishTrackDays}
                onChange={(e) => setPublishTrackDays(Number(e.target.value) || 7)}
                title="自动追踪天数"
                className="rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </div>
            <p className="text-[11px] text-slate-400">
              补录后将同步开启 {publishTarget.cooldown_days} 天防刷屏间隔，并在「发帖效果」中持续追踪 {publishTrackDays} 天。
            </p>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setPublishTarget(null)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700"
              >
                保存并追踪
              </button>
            </div>
          </form>
        </ModalFrame>
      )}
    </div>
  )
}
