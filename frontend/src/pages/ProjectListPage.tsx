import { useCallback, useEffect, useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import {
  Activity,
  ArrowRight,
  Bell,
  ChevronDown,
  ChevronUp,
  ExternalLink,
  FlaskConical,
  FolderGit2,
  Globe,
  Plus,
  RefreshCw,
  Search,
  Star,
  Users,
} from 'lucide-react'
import { api } from '../api/client'
import { ModalFrame } from '../components/ModalFrame'
import type { ApprovalAction, ProjectSummary } from '../types'
import { formatAutonomy, formatPhase } from '../utils/labels'

interface Props {
  onToast: (msg: string) => void
  onGlobalChange: () => void
}

export function ProjectListPage({ onToast, onGlobalChange }: Props) {
  const navigate = useNavigate()
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [pendingActions, setPendingActions] = useState<ApprovalAction[]>([])
  const [query, setQuery] = useState('')
  const [busy, setBusy] = useState(false)
  const [showNewModal, setShowNewModal] = useState(false)
  const [showMoreFields, setShowMoreFields] = useState(false)
  const [newProj, setNewProj] = useState({ slug: '', name: '', repo: '', local_path: '', homepage_url: '' })

  const load = useCallback(async () => {
    const [list, acts] = await Promise.all([api.listProjects(), api.listActions()])
    setProjects(list)
    setPendingActions(acts.filter((a) => a.status === 'pending'))
  }, [])

  useEffect(() => {
    load().catch((e) => onToast(`加载项目列表失败: ${e.message}`))
  }, [load, onToast])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const created = await api.createProject(newProj)
      setShowNewModal(false)
      setNewProj({ slug: '', name: '', repo: '', local_path: '', homepage_url: '' })
      setShowMoreFields(false)
      onGlobalChange()
      onToast(`已添加项目 ${created.name}`)
      navigate(`/projects/${created.slug}`)
    } catch (err) {
      onToast(`创建失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleQuickCollect = async (e: React.MouseEvent, slug: string) => {
    e.preventDefault()
    e.stopPropagation()
    setBusy(true)
    try {
      await api.collectMetrics(slug)
      await load()
      onGlobalChange()
      onToast(`已刷新 ${slug} 最新指标`)
    } catch (err) {
      onToast(`采集失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleQuickResolve = async (a: ApprovalAction, choice: string, label: string) => {
    setBusy(true)
    try {
      await api.resolveAction(a.action_id, { choice, choice_label: label, resolved_via: 'web_ui' })
      await load()
      onGlobalChange()
      onToast(`已确认：${label}`)
    } catch (err) {
      onToast(`操作失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const filtered = projects.filter((p) => {
    const q = query.trim().toLowerCase()
    if (!q) return true
    return (
      p.name.toLowerCase().includes(q) ||
      p.slug.toLowerCase().includes(q) ||
      p.repo.toLowerCase().includes(q)
    )
  })

  const totalRegisteredUsers = projects.reduce((acc, p) => acc + (p.latest_registered_users || 0), 0)
  const totalWau = projects.reduce((acc, p) => acc + (p.latest_wau || 0), 0)
  const totalRunningExps = projects.reduce((acc, p) => acc + (p.running_experiments_count || 0), 0)
  const totalProposedExps = projects.reduce((acc, p) => acc + (p.proposed_experiments_count || 0), 0)
  const totalStars = projects.reduce((acc, p) => acc + p.latest_stars, 0)
  const projectsWithDrafts = projects.filter((p) => (p.proposed_experiments_count || 0) > 0)

  return (
    <div className="mx-auto max-w-6xl space-y-5 px-4 py-6">
      {/* Compact Header & Search */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight text-slate-900">项目列表</h1>
          <p className="mt-0.5 text-xs text-slate-500">点击进入项目查看推广进度、数据效果与迭代任务</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="筛选项目..."
              className="w-44 rounded-lg border border-slate-200 bg-white py-1.5 pl-9 pr-3 text-base focus:border-indigo-500 focus:outline-none sm:w-56 sm:text-sm"
            />
          </div>
          <button
            type="button"
            onClick={() => setShowNewModal(true)}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-700"
          >
            <Plus className="h-4 w-4" />
            添加项目
          </button>
        </div>
      </div>

      {/* Global KPI Strip */}
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-5">
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>管理中项目</span>
            <FolderGit2 className="h-3.5 w-3.5 text-indigo-600" />
          </div>
          <div className="mt-1 text-2xl font-bold">{projects.length}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>累计注册用户</span>
            <Users className="h-3.5 w-3.5 text-indigo-600" />
          </div>
          <div className="mt-1 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold">{totalRegisteredUsers}</span>
            {totalWau > 0 && <span className="text-xs text-slate-400">7日活 {totalWau}</span>}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>增长实验</span>
            <FlaskConical className="h-3.5 w-3.5 text-emerald-600" />
          </div>
          <div className="mt-1 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold">{totalRunningExps}</span>
            {totalProposedExps > 0 && (
              <span className="text-xs font-medium text-indigo-600">{totalProposedExps} 待审核</span>
            )}
          </div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>累计 Stars</span>
            <Star className="h-3.5 w-3.5 text-amber-500" />
          </div>
          <div className="mt-1 text-2xl font-bold">{totalStars}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-3.5">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>待你审核 / 确认</span>
            <Bell className="h-3.5 w-3.5 text-amber-600" />
          </div>
          <div className="mt-1 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold">{pendingActions.length + totalProposedExps}</span>
            {totalProposedExps > 0 && (
              <span className="text-xs text-slate-400">含 {totalProposedExps} 策略</span>
            )}
          </div>
        </div>
      </div>

      {/* Global Pending AI Strategy Proposals Banner */}
      {totalProposedExps > 0 && (
        <div className="rounded-2xl border border-indigo-200 bg-indigo-50/70 p-4">
          <div className="mb-2.5 flex items-center gap-2 text-xs font-semibold text-indigo-900">
            <FlaskConical className="h-4 w-4 text-indigo-600" />
            AI 已自动规划 {totalProposedExps} 条增长实验草案待你审核（可修改微调、驳回或一键批准启动）
          </div>
          <div className="flex flex-wrap gap-2">
            {projectsWithDrafts.map((p) => (
              <Link
                key={p.slug}
                to={`/projects/${p.slug}?tab=experiments`}
                className="inline-flex items-center gap-2 rounded-xl border border-indigo-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-800 transition hover:border-indigo-400 hover:text-indigo-700"
              >
                <span className="font-semibold">{p.name}</span>
                <span className="rounded-full bg-indigo-600 px-2 py-0.5 text-[10px] font-bold text-white">
                  {p.proposed_experiments_count} 条待审
                </span>
                <span className="text-indigo-600">去审核 →</span>
              </Link>
            ))}
          </div>
        </div>
      )}

      {/* Global Pending Approvals Banner */}
      {pendingActions.length > 0 && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50/70 p-4">
          <div className="mb-2.5 flex items-center gap-2 text-xs font-semibold text-amber-900">
            <Bell className="h-4 w-4 text-amber-600" />
            待你确认 ({pendingActions.length}) · 与手机飞书卡片实时同步
          </div>
          <div className="space-y-2">
            {pendingActions.map((a) => (
              <div
                key={a.action_id}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200/80 bg-white p-3"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2 text-xs">
                    <Link
                      to={`/projects/${a.project_slug}`}
                      className="rounded bg-indigo-50 px-1.5 py-0.5 font-medium text-indigo-700 hover:underline"
                    >
                      {a.project_name}
                    </Link>
                    <span className="truncate font-semibold text-slate-800">{a.title}</span>
                  </div>
                  {a.summary && <p className="mt-1 truncate text-xs text-slate-500">{a.summary}</p>}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {(a.buttons.length > 0
                    ? a.buttons
                    : [
                        { label: '同意', choice: 'approve', type: 'primary' as const },
                        { label: '暂缓', choice: 'defer', type: 'danger' as const },
                      ]
                  ).map((b) => (
                    <button
                      key={b.choice}
                      type="button"
                      disabled={busy}
                      onClick={() => handleQuickResolve(a, b.choice, b.label)}
                      className={`rounded-lg px-2.5 py-1 text-xs font-medium ${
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
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Project Cards Grid */}
      {filtered.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center">
          <p className="text-sm text-slate-500">
            {projects.length === 0 ? '尚未添加任何项目，点击右上角「添加项目」创建。' : '没有匹配的项目。'}
          </p>
        </div>
      ) : (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {filtered.map((p) => (
            <Link
              key={p.slug}
              to={`/projects/${p.slug}`}
              className="group flex flex-col justify-between rounded-2xl border border-slate-200 bg-white p-4 transition hover:border-indigo-400 hover:shadow-sm"
            >
              <div>
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <h2 className="truncate text-base font-bold text-slate-900 group-hover:text-indigo-600">
                        {p.name}
                      </h2>
                      {p.pending_actions_count > 0 && (
                        <span className="rounded-full bg-amber-500 px-1.5 py-0.5 text-[10px] font-bold text-white">
                          {p.pending_actions_count} 待确认
                        </span>
                      )}
                      {p.proposed_experiments_count > 0 && (
                        <span className="rounded-full bg-indigo-600 px-1.5 py-0.5 text-[10px] font-bold text-white">
                          {p.proposed_experiments_count} 策略待审
                        </span>
                      )}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-xs text-slate-500">{p.repo}</div>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={(e) => handleQuickCollect(e, p.slug)}
                    title="采集最新指标"
                    className="rounded-lg border border-slate-200 p-1.5 text-slate-400 hover:border-slate-300 hover:bg-slate-50 hover:text-slate-700"
                  >
                    <RefreshCw className={`h-3.5 w-3.5 ${busy ? 'animate-spin' : ''}`} />
                  </button>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-1.5 text-[11px]">
                  <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-medium text-indigo-700">
                    {formatAutonomy(p.autonomy_mode)}
                  </span>
                  <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">{formatPhase(p.phase)}</span>
                </div>

                {p.homepage_url && (
                  <div className="mt-2.5 flex items-center gap-1 truncate text-xs text-slate-500">
                    <Globe className="h-3 w-3 shrink-0 text-slate-400" />
                    <span className="truncate">{p.homepage_url}</span>
                    <ExternalLink className="h-3 w-3 shrink-0 opacity-60" />
                  </div>
                )}
              </div>

              <div className="mt-4 flex items-center justify-between border-t border-slate-100 pt-3 text-xs text-slate-500">
                <div className="flex flex-wrap items-center gap-3">
                  {p.latest_registered_users > 0 && (
                    <span className="inline-flex items-center gap-1 font-semibold text-indigo-700">
                      <Users className="h-3.5 w-3.5" />
                      {p.latest_registered_users} 注册
                    </span>
                  )}
                  {p.latest_wau > 0 && <span className="text-slate-600">7日活 {p.latest_wau}</span>}
                  {p.running_experiments_count > 0 && (
                    <span className="rounded-full bg-indigo-50 px-1.5 py-0.5 text-[11px] font-medium text-indigo-700">
                      {p.running_experiments_count} 实验
                    </span>
                  )}
                  <span className="inline-flex items-center gap-1 font-medium text-slate-700">
                    <Star className="h-3.5 w-3.5 text-amber-500" />
                    {p.latest_stars}
                  </span>
                  {p.active_posts_count > 0 && (
                    <span className="rounded-full bg-sky-50 px-1.5 py-0.5 text-[11px] font-medium text-sky-700">
                      {p.active_posts_count} 帖追踪
                    </span>
                  )}
                  {p.open_feedback_count > 0 && (
                    <span className="rounded-full bg-amber-50 px-1.5 py-0.5 text-[11px] font-medium text-amber-700">
                      {p.open_feedback_count} 待处理反馈
                    </span>
                  )}
                  <span className="inline-flex items-center gap-1">
                    <Activity className={`h-3.5 w-3.5 ${p.latest_site_ok === false ? 'text-rose-500' : 'text-emerald-500'}`} />
                    {p.latest_site_ok === null ? '--' : p.latest_site_ok ? '正常' : '异常'}
                  </span>
                </div>
                <span className="inline-flex items-center gap-1 font-medium text-indigo-600 group-hover:translate-x-0.5 transition">
                  看板 <ArrowRight className="h-3.5 w-3.5" />
                </span>
              </div>
            </Link>
          ))}
        </div>
      )}

      {/* Modal: New Project (core fields first, optional folded) */}
      {showNewModal && (
        <ModalFrame title="添加新项目" onClose={() => setShowNewModal(false)}>
          <form onSubmit={handleCreate} className="space-y-3">
            <input
              required
              placeholder="项目标识（如 quarry，仅小写字母数字）"
              value={newProj.slug}
              onChange={(e) => setNewProj({ ...newProj, slug: e.target.value.toLowerCase() })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              required
              placeholder="项目名称（如 Quarry）"
              value={newProj.name}
              onChange={(e) => setNewProj({ ...newProj, name: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              required
              placeholder="GitHub 仓库（如 cone387/Quarry）"
              value={newProj.repo}
              onChange={(e) => setNewProj({ ...newProj, repo: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <button
              type="button"
              onClick={() => setShowMoreFields((v) => !v)}
              className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-800"
            >
              {showMoreFields ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
              更多选项（官网、本地路径）
            </button>
            {showMoreFields && (
              <div className="space-y-2.5 pt-1">
                <input
                  placeholder="官网 URL（可选，用于探活）"
                  value={newProj.homepage_url}
                  onChange={(e) => setNewProj({ ...newProj, homepage_url: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
                />
                <input
                  placeholder="本地代码路径（可选，如 C:/codespace/github_repos/Quarry）"
                  value={newProj.local_path}
                  onChange={(e) => setNewProj({ ...newProj, local_path: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
                />
              </div>
            )}
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewModal(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                创建并进入看板
              </button>
            </div>
          </form>
        </ModalFrame>
      )}
    </div>
  )
}
