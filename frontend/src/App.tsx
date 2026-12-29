import { useCallback, useEffect, useState } from 'react'
import {
  Activity,
  Bell,
  CheckCircle2,
  Clock,
  ExternalLink,
  FileText,
  GitPullRequest,
  Globe,
  MessageSquare,
  Plus,
  Radio,
  RefreshCw,
  Send,
  Star,
  Zap,
} from 'lucide-react'
import { api } from './api/client'
import { MetricChart } from './components/MetricChart'
import type {
  ApprovalAction,
  ChannelItem,
  FeedbackEntry,
  HealthInfo,
  MetricSnapshot,
  ProjectDetail,
  ProjectSummary,
  TaskItem,
} from './types'

type TabKey = 'board' | 'approvals' | 'channels' | 'feedback' | 'facts'

const STATUS_STYLE: Record<string, string> = {
  pending: 'bg-slate-100 text-slate-700',
  awaiting_approval: 'bg-amber-100 text-amber-800',
  approved: 'bg-indigo-100 text-indigo-800',
  draft_ready: 'bg-sky-100 text-sky-800',
  pr_opened: 'bg-violet-100 text-violet-800',
  merged: 'bg-emerald-100 text-emerald-800',
  done: 'bg-emerald-100 text-emerald-800',
  deferred: 'bg-slate-100 text-slate-500 line-through',
  backlog: 'bg-slate-100 text-slate-500',
}

export default function App() {
  const [health, setHealth] = useState<HealthInfo | null>(null)
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [activeSlug, setActiveSlug] = useState<string>('')
  const [project, setProject] = useState<ProjectDetail | null>(null)
  const [tasks, setTasks] = useState<TaskItem[]>([])
  const [channels, setChannels] = useState<ChannelItem[]>([])
  const [actions, setActions] = useState<ApprovalAction[]>([])
  const [metrics, setMetrics] = useState<MetricSnapshot[]>([])
  const [feedback, setFeedback] = useState<FeedbackEntry[]>([])
  const [tab, setTab] = useState<TabKey>('board')
  const [busy, setBusy] = useState(false)
  const [toast, setToast] = useState<string>('')

  // Modals / forms
  const [showNewProject, setShowNewProject] = useState(false)
  const [newProj, setNewProj] = useState({ slug: '', name: '', repo: '', local_path: '', homepage_url: '' })

  const [showNewTask, setShowNewTask] = useState(false)
  const [newTask, setNewTask] = useState<{
    code: string
    lane: 'engineering' | 'growth'
    tier: number
    priority: number
    title: string
    rationale: string
  }>({ code: '', lane: 'engineering', tier: 1, priority: 5, title: '', rationale: '' })

  const [publishTarget, setPublishTarget] = useState<ChannelItem | null>(null)
  const [publishUrl, setPublishUrl] = useState('')
  const [publishNote, setPublishNote] = useState('')

  const [newFb, setNewFb] = useState<{ category: FeedbackEntry['category']; source: string; content: string }>({
    category: 'feature_request',
    source: 'v2ex',
    content: '',
  })
  const [factsDraft, setFactsDraft] = useState('')

  const notifyToast = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast(''), 3200)
  }

  const loadGlobal = useCallback(async () => {
    const [h, list] = await Promise.all([api.health(), api.listProjects()])
    setHealth(h)
    setProjects(list)
    setActiveSlug((prev) => {
      if (prev && list.some((p) => p.slug === prev)) return prev
      return list[0]?.slug || ''
    })
  }, [])

  const loadProjectData = useCallback(async (slug: string) => {
    if (!slug) return
    const [detail, t, c, a, m, f] = await Promise.all([
      api.getProject(slug),
      api.listTasks(slug),
      api.listChannels(slug),
      api.listActions(slug),
      api.listMetrics(slug),
      api.listFeedback(slug),
    ])
    setProject(detail)
    setFactsDraft(detail.facts_md)
    setTasks(t)
    setChannels(c)
    setActions(a)
    setMetrics(m)
    setFeedback(f)
  }, [])

  useEffect(() => {
    loadGlobal().catch((e) => notifyToast(`加载失败: ${e.message}`))
  }, [loadGlobal])

  useEffect(() => {
    if (activeSlug) {
      loadProjectData(activeSlug).catch((e) => notifyToast(`加载项目失败: ${e.message}`))
    }
  }, [activeSlug, loadProjectData])

  const handleCollect = async () => {
    if (!activeSlug) return
    setBusy(true)
    try {
      await api.collectMetrics(activeSlug)
      await Promise.all([loadGlobal(), loadProjectData(activeSlug)])
      notifyToast('已采集最新 GitHub 指标与官网健康状态')
    } catch (e) {
      notifyToast(`采集失败: ${(e as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCreateProject = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const created = await api.createProject(newProj)
      setShowNewProject(false)
      setNewProj({ slug: '', name: '', repo: '', local_path: '', homepage_url: '' })
      await loadGlobal()
      setActiveSlug(created.slug)
      notifyToast(`已纳管项目 ${created.name}`)
    } catch (err) {
      notifyToast(`创建失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCreateTask = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activeSlug) return
    setBusy(true)
    try {
      await api.createTask(activeSlug, newTask)
      setShowNewTask(false)
      setNewTask({ code: '', lane: 'engineering', tier: 1, priority: 5, title: '', rationale: '' })
      await loadProjectData(activeSlug)
      notifyToast('已添加任务')
    } catch (err) {
      notifyToast(`添加失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleSendApprovalCard = async (task: TaskItem) => {
    if (!activeSlug) return
    setBusy(true)
    try {
      await api.createAction(activeSlug, {
        kind: task.lane === 'engineering' ? 'approve_proposal' : 'approve_growth',
        target_code: task.code,
        title: `放行任务 ${task.code} · ${task.title}`,
        summary: task.rationale || `请审批是否推进 ${task.code}：${task.title}`,
        reference_url: task.pr_url || project?.homepage_url || '',
        buttons: [
          { label: '✅ 同意放行', choice: 'approve', type: 'primary' },
          { label: '⏸ 暂缓', choice: 'defer', type: 'danger' },
        ],
        send_feishu_card: true,
        also_remind: true,
      })
      await Promise.all([loadGlobal(), loadProjectData(activeSlug)])
      notifyToast(`已向飞书发送 ${task.code} 交互审批卡片`)
    } catch (err) {
      notifyToast(`发送卡片失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleResolveAction = async (action: ApprovalAction, choice: string, choiceLabel: string) => {
    setBusy(true)
    try {
      await api.resolveAction(action.action_id, { choice, choice_label: choiceLabel, resolved_via: 'web_ui' })
      await Promise.all([loadGlobal(), loadProjectData(activeSlug)])
      notifyToast(`已处理审批：${choiceLabel}`)
    } catch (err) {
      notifyToast(`操作失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleMarkPublished = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activeSlug || !publishTarget) return
    setBusy(true)
    try {
      await api.publishChannel(activeSlug, publishTarget.channel_key, {
        post_url: publishUrl,
        event_note: publishNote || `发布至 ${publishTarget.label}`,
      })
      setPublishTarget(null)
      setPublishUrl('')
      setPublishNote('')
      await Promise.all([loadGlobal(), loadProjectData(activeSlug)])
      notifyToast(`已登记发布记录并启动 ${publishTarget.cooldown_days} 天冷却锁`)
    } catch (err) {
      notifyToast(`登记失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleSaveFacts = async () => {
    if (!activeSlug) return
    setBusy(true)
    try {
      await api.updateProject(activeSlug, { facts_md: factsDraft })
      notifyToast('唯一事实源已保存')
    } catch (err) {
      notifyToast(`保存失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCreateFeedback = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!activeSlug || !newFb.content.trim()) return
    setBusy(true)
    try {
      await api.createFeedback(activeSlug, newFb)
      setNewFb({ category: 'feature_request', source: 'v2ex', content: '' })
      await loadProjectData(activeSlug)
      notifyToast('反馈已入池')
    } catch (err) {
      notifyToast(`录入失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const engTasks = tasks.filter((t) => t.lane === 'engineering')
  const growthTasks = tasks.filter((t) => t.lane === 'growth')
  const pendingActions = actions.filter((a) => a.status === 'pending')

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Topbar */}
      <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
              <Radio className="h-4 w-4" />
            </div>
            <div>
              <div className="text-sm font-semibold tracking-tight">Beacon</div>
              <div className="hidden text-[11px] text-slate-500 sm:block">多项目自主推广与工程增长控制面</div>
            </div>
          </div>

          <div className="flex items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
                health?.feishu_bridge.connected ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'
              }`}
              title={health?.feishu_bridge.last_error || '飞书长连接交互卡片网关状态'}
            >
              <span
                className={`h-2 w-2 rounded-full ${health?.feishu_bridge.connected ? 'bg-emerald-500' : 'bg-slate-400'}`}
              />
              飞书长连接{health?.feishu_bridge.connected ? '在线' : '未启用'}
            </span>
            <button
              type="button"
              onClick={() => setShowNewProject(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
            >
              <Plus className="h-3.5 w-3.5" />
              纳管新项目
            </button>
          </div>
        </div>
      </header>

      {toast && (
        <div className="fixed bottom-4 right-4 z-50 rounded-xl bg-slate-900 px-4 py-2.5 text-sm text-white shadow-lg">
          {toast}
        </div>
      )}

      <div className="mx-auto grid max-w-7xl gap-5 px-4 py-5 lg:grid-cols-[240px_1fr]">
        {/* Project Sidebar */}
        <aside className="space-y-2">
          <div className="px-1 text-xs font-semibold uppercase tracking-wider text-slate-400">
            纳管项目 ({projects.length})
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-1">
            {projects.map((p) => {
              const selected = p.slug === activeSlug
              return (
                <button
                  key={p.slug}
                  type="button"
                  onClick={() => setActiveSlug(p.slug)}
                  className={`w-full rounded-xl border p-3 text-left transition ${
                    selected
                      ? 'border-indigo-500 bg-white shadow-sm ring-1 ring-indigo-500/20'
                      : 'border-slate-200 bg-white/70 hover:border-slate-300 hover:bg-white'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="truncate text-sm font-semibold">{p.name}</span>
                    {p.pending_actions_count > 0 && (
                      <span className="rounded-full bg-amber-500 px-1.5 py-0.5 text-[10px] font-bold text-white">
                        {p.pending_actions_count}
                      </span>
                    )}
                  </div>
                  <div className="mt-0.5 truncate text-xs text-slate-500">{p.repo}</div>
                  <div className="mt-2 flex items-center gap-3 text-xs text-slate-500">
                    <span className="inline-flex items-center gap-1">
                      <Star className="h-3 w-3 text-amber-500" />
                      {p.latest_stars}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Zap className="h-3 w-3 text-emerald-500" />
                      {p.ready_channels_count} 渠道就绪
                    </span>
                  </div>
                </button>
              )
            })}
          </div>
        </aside>

        {/* Main Panel */}
        <main className="min-w-0 space-y-5">
          {!project ? (
            <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-10 text-center">
              <p className="text-sm text-slate-500">暂无项目，点击右上角「纳管新项目」开始。</p>
            </div>
          ) : (
            <>
              {/* Project Header */}
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-200 bg-white p-4">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-lg font-bold tracking-tight">{project.name}</h1>
                    <span className="rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs font-medium text-indigo-700">
                      {project.autonomy_mode}
                    </span>
                    <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">{project.phase}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-3 text-xs text-slate-500">
                    <a
                      href={`https://github.com/${project.repo}`}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 hover:text-indigo-600"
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
                <div className="flex items-center gap-2">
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
                    onClick={() => setShowNewTask(true)}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    新建任务
                  </button>
                </div>
              </div>

              {/* KPI Strip */}
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-white p-3.5">
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>GitHub Stars</span>
                    <Star className="h-3.5 w-3.5 text-amber-500" />
                  </div>
                  <div className="mt-1.5 text-2xl font-bold">{project.latest_stars}</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5">
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>待审批事项</span>
                    <Bell className="h-3.5 w-3.5 text-amber-600" />
                  </div>
                  <div className="mt-1.5 text-2xl font-bold">{pendingActions.length}</div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5">
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>可发射渠道</span>
                    <Zap className="h-3.5 w-3.5 text-emerald-600" />
                  </div>
                  <div className="mt-1.5 text-2xl font-bold">
                    {project.ready_channels_count}
                    <span className="ml-1 text-xs font-normal text-slate-400">/ {channels.length}</span>
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-3.5">
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>官网健康</span>
                    <Activity className="h-3.5 w-3.5 text-indigo-600" />
                  </div>
                  <div className="mt-1.5 text-lg font-bold">
                    {project.latest_site_ok === null ? '未检测' : project.latest_site_ok ? '200 正常' : '异常'}
                  </div>
                </div>
              </div>

              {/* Tabs */}
              <div className="flex gap-1 overflow-x-auto border-b border-slate-200">
                {(
                  [
                    ['board', '双泳道 & 趋势'],
                    ['approvals', `审批中心 (${pendingActions.length})`],
                    ['channels', `渠道冷却 (${channels.length})`],
                    ['feedback', `反馈池 (${feedback.length})`],
                    ['facts', '唯一事实源'],
                  ] as [TabKey, string][]
                ).map(([k, label]) => (
                  <button
                    key={k}
                    type="button"
                    onClick={() => setTab(k)}
                    className={`whitespace-nowrap border-b-2 px-3.5 py-2 text-xs font-medium transition ${
                      tab === k
                        ? 'border-indigo-600 text-indigo-600'
                        : 'border-transparent text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              {/* Tab 1: Dual Lane Board + Trend */}
              {tab === 'board' && (
                <div className="space-y-4">
                  <div className="rounded-2xl border border-slate-200 bg-white p-4">
                    <MetricChart data={metrics} />
                  </div>

                  <div className="grid gap-4 md:grid-cols-2">
                    {[
                      { title: '工程优化泳道 (Build & PR)', items: engTasks, icon: GitPullRequest },
                      { title: '自主推广泳道 (Growth)', items: growthTasks, icon: Send },
                    ].map(({ title, items, icon: LaneIcon }) => (
                      <div key={title} className="rounded-2xl border border-slate-200 bg-white p-4">
                        <div className="mb-3 flex items-center justify-between">
                          <h2 className="flex items-center gap-1.5 text-sm font-semibold">
                            <LaneIcon className="h-4 w-4 text-indigo-600" />
                            {title}
                          </h2>
                          <span className="text-xs text-slate-400">{items.length} 项</span>
                        </div>
                        <div className="space-y-2.5">
                          {items.map((t) => (
                            <div key={t.id} className="rounded-xl border border-slate-100 bg-slate-50/70 p-3">
                              <div className="flex items-start justify-between gap-2">
                                <div className="text-xs font-semibold text-slate-800">
                                  <span className="mr-1.5 rounded bg-slate-200 px-1.5 py-0.5 font-mono text-[11px]">
                                    {t.code}
                                  </span>
                                  {t.title}
                                </div>
                                <span
                                  className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                                    STATUS_STYLE[t.status] || 'bg-slate-100 text-slate-600'
                                  }`}
                                >
                                  {t.status}
                                </span>
                              </div>
                              {t.rationale && <p className="mt-1.5 text-xs text-slate-500">{t.rationale}</p>}
                              <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px]">
                                <span className="text-slate-400">Tier {t.tier}</span>
                                {t.pr_url && (
                                  <a
                                    href={t.pr_url}
                                    target="_blank"
                                    rel="noreferrer"
                                    className="text-indigo-600 hover:underline"
                                  >
                                    查看 PR ↗
                                  </a>
                                )}
                                {t.status !== 'merged' && t.status !== 'done' && (
                                  <button
                                    type="button"
                                    disabled={busy}
                                    onClick={() => handleSendApprovalCard(t)}
                                    className="ml-auto rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700 hover:bg-indigo-100"
                                  >
                                    推飞书审批卡
                                  </button>
                                )}
                              </div>
                            </div>
                          ))}
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Tab 2: Approvals */}
              {tab === 'approvals' && (
                <div className="space-y-3">
                  {actions.length === 0 ? (
                    <div className="rounded-2xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-400">
                      暂无审批记录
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
                              {a.status === 'pending' ? '待放行' : '已处理'}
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
                                  { label: '同意放行', choice: 'approve', type: 'primary' as const },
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
                          <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-emerald-700">
                            <CheckCircle2 className="h-4 w-4" />
                            <span>决定：{a.choice_label || a.choice}</span>
                            <span className="text-slate-400">来源：{a.resolved_via || 'unknown'}</span>
                            {a.resolved_at && (
                              <span className="text-slate-400">{new Date(a.resolved_at).toLocaleString()}</span>
                            )}
                          </div>
                        )}
                      </div>
                    ))
                  )}
                </div>
              )}

              {/* Tab 3: Channels & Cooldown */}
              {tab === 'channels' && (
                <div className="overflow-x-auto rounded-2xl border border-slate-200 bg-white">
                  <table className="w-full min-w-[640px] text-left text-xs">
                    <thead className="border-b border-slate-200 bg-slate-50 text-slate-500">
                      <tr>
                        <th className="px-4 py-2.5 font-medium">渠道</th>
                        <th className="px-4 py-2.5 font-medium">冷却规则</th>
                        <th className="px-4 py-2.5 font-medium">当前状态</th>
                        <th className="px-4 py-2.5 font-medium">上次发布</th>
                        <th className="px-4 py-2.5 text-right font-medium">操作</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {channels.map((c) => (
                        <tr key={c.id} className="hover:bg-slate-50/60">
                          <td className="px-4 py-2.5">
                            <div className="font-medium text-slate-800">{c.label}</div>
                            <div className="text-[11px] text-slate-400">{c.mode}</div>
                          </td>
                          <td className="px-4 py-2.5 text-slate-600">{c.cooldown_days} 天</td>
                          <td className="px-4 py-2.5">
                            {c.is_eligible ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 font-medium text-emerald-700">
                                <Zap className="h-3 w-3" />可发射
                              </span>
                            ) : c.cooldown_remaining_days > 0 ? (
                              <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2 py-0.5 font-medium text-amber-700">
                                <Clock className="h-3 w-3" />冷却剩 {c.cooldown_remaining_days} 天
                              </span>
                            ) : (
                              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">{c.status}</span>
                            )}
                          </td>
                          <td className="px-4 py-2.5 text-slate-500">
                            {c.last_post_url ? (
                              <a href={c.last_post_url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline">
                                查看贴文 ↗
                              </a>
                            ) : (
                              '未发布'
                            )}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            <button
                              type="button"
                              onClick={() => setPublishTarget(c)}
                              className="rounded-md border border-slate-200 px-2.5 py-1 text-slate-700 hover:bg-slate-100"
                            >
                              登记发帖
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}

              {/* Tab 4: Feedback */}
              {tab === 'feedback' && (
                <div className="space-y-4">
                  <form onSubmit={handleCreateFeedback} className="grid gap-2 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-[150px_120px_1fr_auto]">
                    <select
                      value={newFb.category}
                      onChange={(e) => setNewFb({ ...newFb, category: e.target.value as FeedbackEntry['category'] })}
                      className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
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
                      className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                    />
                    <input
                      value={newFb.content}
                      onChange={(e) => setNewFb({ ...newFb, content: e.target.value })}
                      placeholder="录入用户吐槽、建议或好评素材..."
                      className="rounded-lg border border-slate-200 px-3 py-2 text-sm"
                    />
                    <button
                      type="submit"
                      disabled={busy}
                      className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
                    >
                      录入
                    </button>
                  </form>
                  <div className="space-y-2">
                    {feedback.map((f) => (
                      <div key={f.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3.5 text-xs">
                        <div className="space-y-1">
                          <div className="flex items-center gap-2">
                            <MessageSquare className="h-3.5 w-3.5 text-indigo-500" />
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px]">{f.category}</span>
                            <span className="text-slate-400">来源：{f.source}</span>
                          </div>
                          <p className="text-slate-700">{f.content}</p>
                        </div>
                        <button
                          type="button"
                          onClick={async () => {
                            await api.updateFeedback(activeSlug, f.id, { status: f.status === 'resolved' ? 'open' : 'resolved' })
                            await loadProjectData(activeSlug)
                          }}
                          className={`rounded-full px-2.5 py-1 text-[11px] font-medium ${
                            f.status === 'resolved' ? 'bg-emerald-100 text-emerald-700' : 'bg-amber-100 text-amber-800'
                          }`}
                        >
                          {f.status}
                        </button>
                      </div>
                    ))}
                  </div>
                </div>
              )}

              {/* Tab 5: Facts */}
              {tab === 'facts' && (
                <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2 text-sm font-semibold">
                      <FileText className="h-4 w-4 text-indigo-600" />
                      唯一事实源 (`facts.md`，防止 AI 宣传未上线功能)
                    </div>
                    <button
                      type="button"
                      disabled={busy}
                      onClick={handleSaveFacts}
                      className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
                    >
                      保存事实源
                    </button>
                  </div>
                  <textarea
                    value={factsDraft}
                    onChange={(e) => setFactsDraft(e.target.value)}
                    rows={18}
                    className="w-full rounded-xl border border-slate-200 bg-slate-50 p-3 font-mono text-sm leading-relaxed focus:border-indigo-500 focus:bg-white focus:outline-none"
                  />
                </div>
              )}
            </>
          )}
        </main>
      </div>

      {/* Modal: New Project */}
      {showNewProject && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={handleCreateProject} className="w-full max-w-md space-y-3 rounded-2xl bg-white p-5 shadow-xl">
            <h2 className="text-base font-semibold">纳管新项目</h2>
            <input
              required
              placeholder="Slug（如 quarry，仅小写字母数字）"
              value={newProj.slug}
              onChange={(e) => setNewProj({ ...newProj, slug: e.target.value.toLowerCase() })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
            <input
              required
              placeholder="项目展示名称（如 Quarry）"
              value={newProj.name}
              onChange={(e) => setNewProj({ ...newProj, name: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
            <input
              required
              placeholder="GitHub 仓库（如 cone387/Quarry）"
              value={newProj.repo}
              onChange={(e) => setNewProj({ ...newProj, repo: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
            <input
              placeholder="本地代码路径（可选）"
              value={newProj.local_path}
              onChange={(e) => setNewProj({ ...newProj, local_path: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
            <input
              placeholder="官网 URL（可选）"
              value={newProj.homepage_url}
              onChange={(e) => setNewProj({ ...newProj, homepage_url: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewProject(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button type="submit" disabled={busy} className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white">
                创建并初始化渠道
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Modal: New Task */}
      {showNewTask && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={handleCreateTask} className="w-full max-w-md space-y-3 rounded-2xl bg-white p-5 shadow-xl">
            <h2 className="text-base font-semibold">新建任务</h2>
            <div className="grid grid-cols-2 gap-2">
              <input
                required
                placeholder="编号如 E5 / G5"
                value={newTask.code}
                onChange={(e) => setNewTask({ ...newTask, code: e.target.value })}
                className="rounded-lg border border-slate-200 px-3 py-2"
              />
              <select
                value={newTask.lane}
                onChange={(e) => setNewTask({ ...newTask, lane: e.target.value as 'engineering' | 'growth' })}
                className="rounded-lg border border-slate-200 px-3 py-2"
              >
                <option value="engineering">工程优化</option>
                <option value="growth">推广分发</option>
              </select>
            </div>
            <input
              required
              placeholder="任务标题"
              value={newTask.title}
              onChange={(e) => setNewTask({ ...newTask, title: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
            <textarea
              placeholder="背景 / 理由"
              rows={3}
              value={newTask.rationale}
              onChange={(e) => setNewTask({ ...newTask, rationale: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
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
        </div>
      )}

      {/* Modal: Mark Channel Published */}
      {publishTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4">
          <form onSubmit={handleMarkPublished} className="w-full max-w-md space-y-3 rounded-2xl bg-white p-5 shadow-xl">
            <h2 className="text-base font-semibold">登记发帖 · {publishTarget.label}</h2>
            <input
              required
              type="url"
              placeholder="帖子 URL（如 https://www.v2ex.com/t/...）"
              value={publishUrl}
              onChange={(e) => setPublishUrl(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
            <input
              placeholder="事件备注（显示在趋势图锚点，如 V2EX 首发）"
              value={publishNote}
              onChange={(e) => setPublishNote(e.target.value)}
              className="w-full rounded-lg border border-slate-200 px-3 py-2"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setPublishTarget(null)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button type="submit" disabled={busy} className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white">
                确认登记并锁定冷却
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
