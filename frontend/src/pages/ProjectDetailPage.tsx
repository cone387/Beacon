import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import {
  Activity,
  ArrowLeft,
  Bell,
  BellOff,
  CheckCircle2,
  Clock,
  Copy,
  ExternalLink,
  FileText,
  GitPullRequest,
  Globe,
  MessageSquare,
  Play,
  Plus,
  RefreshCw,
  Send,
  Star,
  X,
  Zap,
} from 'lucide-react'
import { api } from '../api/client'
import { MetricChart } from '../components/MetricChart'
import type {
  ApprovalAction,
  ChannelItem,
  FeedbackEntry,
  ManualTriggerMode,
  MetricSnapshot,
  ProjectDetail,
  TaskItem,
} from '../types'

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

const DISPATCH_BADGE: Record<string, { label: string; cls: string }> = {
  queued: { label: '排队待本机执行', cls: 'bg-sky-100 text-sky-800' },
  running: { label: '本机执行中', cls: 'bg-indigo-100 text-indigo-800' },
  done: { label: '已执行完成', cls: 'bg-emerald-100 text-emerald-800' },
  failed: { label: '执行失败', cls: 'bg-rose-100 text-rose-800' },
  none: { label: '未派发', cls: 'bg-slate-100 text-slate-600' },
}

interface Props {
  onToast: (msg: string) => void
  onGlobalChange: () => void
}

export function ProjectDetailPage({ onToast, onGlobalChange }: Props) {
  const { slug = '' } = useParams<{ slug: string }>()
  const [project, setProject] = useState<ProjectDetail | null>(null)
  const [tasks, setTasks] = useState<TaskItem[]>([])
  const [channels, setChannels] = useState<ChannelItem[]>([])
  const [actions, setActions] = useState<ApprovalAction[]>([])
  const [metrics, setMetrics] = useState<MetricSnapshot[]>([])
  const [feedback, setFeedback] = useState<FeedbackEntry[]>([])
  const [tab, setTab] = useState<TabKey>('board')
  const [loading, setLoading] = useState(true)
  const [busy, setBusy] = useState(false)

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
  const [showRunModal, setShowRunModal] = useState(false)
  const [runMode, setRunMode] = useState<ManualTriggerMode>('optimize_loop')
  const [runFocus, setRunFocus] = useState('')

  const load = useCallback(async () => {
    if (!slug) return
    setLoading(true)
    try {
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
      await api.collectMetrics(slug)
      await load()
      onGlobalChange()
      onToast('已采集最新 GitHub 指标与官网健康状态')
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
      setNewTask({ code: '', lane: 'engineering', tier: 1, priority: 5, title: '', rationale: '' })
      await load()
      onToast('已添加任务')
    } catch (err) {
      onToast(`添加失败: ${(err as Error).message}`)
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
      await load()
      onGlobalChange()
      onToast(`已发送 ${task.code} 飞书交互审批卡片`)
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
      onToast(`已处理审批：${choiceLabel}`)
    } catch (err) {
      onToast(`操作失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleRequeueAction = async (action: ApprovalAction) => {
    setBusy(true)
    try {
      await api.requeueAction(action.action_id, { note: '从 Web 看板重新派发给本机 Runner' })
      await load()
      onToast(`已将 ${action.action_id} 重新加入本机执行队列`)
    } catch (err) {
      onToast(`重新派发失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleMarkPublished = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!publishTarget) return
    setBusy(true)
    try {
      await api.publishChannel(slug, publishTarget.channel_key, {
        post_url: publishUrl,
        event_note: publishNote || `发布至 ${publishTarget.label}`,
      })
      setPublishTarget(null)
      setPublishUrl('')
      setPublishNote('')
      await load()
      onGlobalChange()
      onToast(`已登记发帖并启动 ${publishTarget.cooldown_days} 天冷却锁`)
    } catch (err) {
      onToast(`登记失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleSaveFacts = async () => {
    setBusy(true)
    try {
      await api.updateProject(slug, { facts_md: factsDraft })
      onToast('唯一事实源已保存')
    } catch (err) {
      onToast(`保存失败: ${(err as Error).message}`)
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
      onToast('已复制项目优化 Loop Prompt，可直接粘贴到对话运行')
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
      onToast(`已派发「${act.title}」，本机 Runner 将在 1 分钟内自动认领执行`)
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
      setNewFb({ category: 'feature_request', source: 'v2ex', content: '' })
      await load()
      onToast('反馈已入池')
    } catch (err) {
      onToast(`录入失败: ${(err as Error).message}`)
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
              {project.autonomy_mode}
            </span>
            <span className="rounded-full bg-slate-100 px-2.5 py-0.5 text-xs text-slate-600">{project.phase}</span>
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
            立即运行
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

      {/* Detail Tabs */}
      <div className="flex gap-1 overflow-x-auto border-b border-slate-200">
        {(
          [
            ['board', '项目看板 & 趋势'],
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
              tab === k ? 'border-indigo-600 text-indigo-600' : 'border-transparent text-slate-500 hover:text-slate-800'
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
                          <a href={t.pr_url} target="_blank" rel="noreferrer" className="text-indigo-600 hover:underline">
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
                      <span className="text-slate-400">来源：{a.resolved_via || 'unknown'}</span>
                      {a.resolved_at && <span className="text-slate-400">{new Date(a.resolved_at).toLocaleString()}</span>}
                      {a.dispatch_status !== 'queued' && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleRequeueAction(a)}
                          className="ml-auto rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50"
                        >
                          重新派发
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
          <form
            onSubmit={handleCreateFeedback}
            className="grid gap-2 rounded-2xl border border-slate-200 bg-white p-4 sm:grid-cols-[150px_120px_1fr_auto]"
          >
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
              <div
                key={f.id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200 bg-white p-3.5 text-xs"
              >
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
                    await api.updateFeedback(slug, f.id, { status: f.status === 'resolved' ? 'open' : 'resolved' })
                    await load()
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
              placeholder="背景 / 理由（可选）"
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

      {/* Modal: Manual Trigger & Copy Loop Prompt */}
      {showRunModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/40 p-4 backdrop-blur-sm">
          <form onSubmit={handleTriggerRun} className="w-full max-w-lg space-y-4 rounded-2xl bg-white p-5 shadow-xl">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-base font-semibold text-slate-900">手动触发 · {project.name}</h2>
                <p className="text-xs text-slate-500">提交后 1 分钟内由本机 Runner 自动认领并推回执</p>
              </div>
              <button
                type="button"
                onClick={() => setShowRunModal(false)}
                className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-2">
              {(
                [
                  ['optimize_loop', '🚀 一键优化 Loop', '全链路盘点 → 选最高 ROI → 改代码提 PR'],
                  ['build', '🛠 工程优化提 PR', '认领工程队列 Top 1 任务并提 PR'],
                  ['pulse', '📡 每日脉冲 & 推广', '采指标、分诊反馈并推 1 个渠道'],
                  ['review', '📊 战略复盘重排', '归因复盘并重排工程/推广优先级'],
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
                placeholder="例如：优先排查官网转化漏斗 / 补齐 ARM64 Docker 构建 / 优先推进 Linux.do 渠道..."
                value={runFocus}
                onChange={(e) => setRunFocus(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2 text-xs focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
              <button
                type="button"
                onClick={handleCopyLoopPrompt}
                className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100"
              >
                <Copy className="h-3.5 w-3.5" />
                复制 Loop Prompt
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
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white"
              >
                确认登记并锁定冷却
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
