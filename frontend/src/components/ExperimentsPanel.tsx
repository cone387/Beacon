import { useState } from 'react'
import {
  AlertTriangle,
  BarChart3,
  BookOpen,
  CheckCircle2,
  Compass,
  FlaskConical,
  GitBranch,
  Lightbulb,
  MessageCircle,
  Play,
  Plus,
  Send,
  ShieldAlert,
  Sparkles,
  Trash2,
  Wrench,
} from 'lucide-react'
import { api } from '../api/client'
import { ModalFrame } from './ModalFrame'
import type {
  AgentBottleneck,
  AgentRole,
  GrowthExperiment,
  StrategyMemory,
  StrategyMemoryType,
} from '../types'
import {
  formatAgentRole,
  formatExperimentStatus,
  formatMemoryType,
  formatMetricKey,
} from '../utils/labels'

interface Props {
  slug: string
  northStarMetric: string
  currentNorthStarValue: number
  experiments: GrowthExperiment[]
  memories: StrategyMemory[]
  bottlenecks: AgentBottleneck[]
  busy: boolean
  setBusy: (b: boolean) => void
  onReload: () => Promise<void>
  onToast: (msg: string) => void
}

type ExpFilter = 'active' | 'proposed' | 'finished'

const AGENT_CARDS: Array<{
  role: AgentRole
  title: string
  desc: string
  icon: typeof BarChart3
}> = [
  { role: 'analyst', title: '指标与归因分析', desc: '拉取一手注册/活跃数据，定位当前漏斗最大卡点', icon: BarChart3 },
  { role: 'strategist', title: '策略与实验官', desc: '裁决到期实验、更新策略记忆库并变异下一轮实验', icon: Compass },
  { role: 'content', title: '多策略内容分发', desc: '按有效打法与策略流派产出差异化内容并推进发布', icon: Send },
  { role: 'cro', title: '漏斗工程优化', desc: '针对数据证明漏水的注册/激活卡点提 PR 修复', icon: Wrench },
  { role: 'community', title: '互动与口碑运营', desc: '追踪发帖评论与反馈，聚类痛点沉淀种子用户', icon: MessageCircle },
]

const EXP_STATUS_BADGE: Record<string, string> = {
  proposed: 'bg-slate-100 text-slate-700',
  running: 'bg-sky-50 text-sky-700',
  evaluating: 'bg-amber-100 text-amber-800',
  won: 'bg-emerald-100 text-emerald-800',
  lost: 'bg-rose-50 text-rose-700',
  mutated: 'bg-indigo-50 text-indigo-700',
  cancelled: 'bg-slate-100 text-slate-500',
}

export function ExperimentsPanel({
  slug,
  northStarMetric,
  currentNorthStarValue,
  experiments,
  memories,
  bottlenecks,
  busy,
  setBusy,
  onReload,
  onToast,
}: Props) {
  const [expFilter, setExpFilter] = useState<ExpFilter>('active')
  const [memTab, setMemTab] = useState<StrategyMemoryType>('winning_playbook')

  const defaultTargetStr = String(Math.max(5, Math.ceil(currentNorthStarValue) + 5))

  // Create Experiment Modal
  const [showNewExp, setShowNewExp] = useState(false)
  const [newExp, setNewExp] = useState<{
    title: string
    agent_role: AgentRole
    strategy_tag: string
    hypothesis: string
    execution_plan: string
    target_metric: string
    target_value: string
    observation_days: string
    start_now: boolean
    dispatch_agent: boolean
  }>({
    title: '',
    agent_role: 'content',
    strategy_tag: '',
    hypothesis: '',
    execution_plan: '',
    target_metric: northStarMetric || 'registered_users',
    target_value: defaultTargetStr,
    observation_days: '7',
    start_now: true,
    dispatch_agent: true,
  })

  // Evaluate Experiment Modal
  const [evalTarget, setEvalTarget] = useState<GrowthExperiment | null>(null)
  const [evalForm, setEvalForm] = useState<{
    verdict: 'auto' | 'won' | 'lost'
    actual_value: string
    verdict_summary: string
    next_mutation: string
    auto_record_memory: boolean
  }>({ verdict: 'auto', actual_value: '', verdict_summary: '', next_mutation: '', auto_record_memory: true })

  // Mutate Experiment Modal
  const [mutateTarget, setMutateTarget] = useState<GrowthExperiment | null>(null)
  const [mutateForm, setMutateForm] = useState({
    title: '',
    strategy_tag: '',
    hypothesis: '',
    execution_plan: '',
    target_value: defaultTargetStr,
    observation_days: '7',
    start_now: true,
    dispatch_agent: true,
  })

  // Create Memory Modal
  const [showNewMem, setShowNewMem] = useState(false)
  const [newMem, setNewMem] = useState<{
    memory_type: StrategyMemoryType
    strategy_tag: string
    title: string
    content: string
    evidence: string
  }>({
    memory_type: 'winning_playbook',
    strategy_tag: '',
    title: '',
    content: '',
    evidence: '',
  })

  const activeExps = experiments.filter((e) => e.status === 'running' || e.status === 'evaluating')
  const proposedExps = experiments.filter((e) => e.status === 'proposed')
  const finishedExps = experiments.filter((e) => ['won', 'lost', 'mutated', 'cancelled'].includes(e.status))
  const visibleExps = expFilter === 'active' ? activeExps : expFilter === 'proposed' ? proposedExps : finishedExps

  const visibleMemories = memories.filter((m) => m.memory_type === memTab)

  const handleDispatchRole = async (role: AgentRole, focus = '') => {
    setBusy(true)
    try {
      const act = await api.dispatchAgent(slug, { role, focus })
      await onReload()
      onToast(`已派发「${formatAgentRole(role)}」（${act.title}），1 分钟内由本机自动认领`)
    } catch (err) {
      onToast(`派发失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const openNewExpModal = () => {
    setNewExp({
      title: '',
      agent_role: 'content',
      strategy_tag: '',
      hypothesis: '',
      execution_plan: '',
      target_metric: northStarMetric || 'registered_users',
      target_value: String(Math.max(5, Math.ceil(currentNorthStarValue) + 5)),
      observation_days: '7',
      start_now: true,
      dispatch_agent: true,
    })
    setShowNewExp(true)
  }

  const handleCreateExp = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      const parsedTarget = Number(newExp.target_value)
      const parsedDays = Math.max(1, Math.min(90, Number(newExp.observation_days) || 7))
      await api.createExperiment(slug, {
        title: newExp.title.trim(),
        agent_role: newExp.agent_role,
        strategy_tag: newExp.strategy_tag.trim() || '核心切口',
        hypothesis: newExp.hypothesis.trim(),
        execution_plan: newExp.execution_plan.trim(),
        target_metric: newExp.target_metric,
        target_value: Number.isFinite(parsedTarget) && parsedTarget > 0 ? parsedTarget : 0,
        observation_days: parsedDays,
        start_now: newExp.start_now,
        dispatch_agent: newExp.dispatch_agent,
      })
      setShowNewExp(false)
      await onReload()
      onToast(newExp.start_now ? '增长实验已启动并进入自动追踪' : '增长实验提案已创建')
    } catch (err) {
      onToast(`创建实验失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleStartExp = async (exp: GrowthExperiment) => {
    setBusy(true)
    try {
      await api.startExperiment(slug, exp.id, { dispatch_agent: true })
      await onReload()
      onToast(`实验 ${exp.code} 已启动并派发给「${formatAgentRole(exp.agent_role)}」`)
    } catch (err) {
      onToast(`启动失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const openEvalModal = (exp: GrowthExperiment) => {
    setEvalTarget(exp)
    setEvalForm({
      verdict: 'auto',
      actual_value: '',
      verdict_summary: exp.verdict_summary || '',
      next_mutation: exp.next_mutation || '',
      auto_record_memory: true,
    })
  }

  const handleEvaluateExp = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!evalTarget) return
    setBusy(true)
    try {
      const manualActual = evalForm.actual_value.trim() ? Number(evalForm.actual_value) : undefined
      const res = await api.evaluateExperiment(slug, evalTarget.id, {
        verdict: evalForm.verdict === 'auto' ? undefined : evalForm.verdict,
        actual_value: manualActual !== undefined && Number.isFinite(manualActual) ? manualActual : undefined,
        verdict_summary: evalForm.verdict_summary,
        next_mutation: evalForm.next_mutation,
        auto_record_memory: evalForm.auto_record_memory,
      })
      setEvalTarget(null)
      await onReload()
      onToast(
        res.memory
          ? `实验 ${res.experiment.code} 已裁决（${formatExperimentStatus(res.experiment.status)}）并沉淀进策略记忆库`
          : `实验 ${res.experiment.code} 已完成数据裁决`,
      )
    } catch (err) {
      onToast(`裁决失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const openMutateModal = (exp: GrowthExperiment) => {
    setMutateTarget(exp)
    setMutateForm({
      title: exp.next_mutation ? exp.next_mutation.slice(0, 80) : `${exp.title}（迭代变异）`,
      strategy_tag: `${exp.strategy_tag}_v2`,
      hypothesis: exp.next_mutation || '',
      execution_plan: '',
      target_value: String(Math.max(exp.target_value, Math.ceil(exp.live_metric_value) + 2)),
      observation_days: String(exp.observation_days || 7),
      start_now: true,
      dispatch_agent: true,
    })
  }

  const handleMutateExp = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!mutateTarget) return
    setBusy(true)
    try {
      const parsedTarget = Number(mutateForm.target_value)
      const parsedDays = Math.max(1, Math.min(90, Number(mutateForm.observation_days) || 7))
      const res = await api.mutateExperiment(slug, mutateTarget.id, {
        title: mutateForm.title.trim(),
        strategy_tag: mutateForm.strategy_tag.trim(),
        hypothesis: mutateForm.hypothesis.trim(),
        execution_plan: mutateForm.execution_plan.trim(),
        target_value: Number.isFinite(parsedTarget) && parsedTarget > 0 ? parsedTarget : undefined,
        observation_days: parsedDays,
        start_now: mutateForm.start_now,
        dispatch_agent: mutateForm.dispatch_agent,
      })
      setMutateTarget(null)
      await onReload()
      onToast(`已从 ${mutateTarget.code} 衍生新实验 ${res.experiment.code}`)
    } catch (err) {
      onToast(`变异失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleDeleteExp = async (exp: GrowthExperiment) => {
    if (!window.confirm(`确认删除实验 ${exp.code} · ${exp.title}？`)) return
    setBusy(true)
    try {
      await api.deleteExperiment(slug, exp.id)
      await onReload()
      onToast(`已删除实验 ${exp.code}`)
    } catch (err) {
      onToast(`删除失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleCreateMem = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    try {
      await api.createMemory(slug, {
        ...newMem,
        strategy_tag: newMem.strategy_tag.trim() || '核心切口',
        title: newMem.title.trim(),
        content: newMem.content.trim(),
      })
      setShowNewMem(false)
      setNewMem({ memory_type: memTab, strategy_tag: '', title: '', content: '', evidence: '' })
      await onReload()
      onToast('已沉淀策略记忆，后续 Agent 启动时将自动加载')
    } catch (err) {
      onToast(`保存失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  const handleDeleteMem = async (m: StrategyMemory) => {
    if (!window.confirm(`确认移除策略记忆「${m.title}」？`)) return
    setBusy(true)
    try {
      await api.deleteMemory(slug, m.id)
      await onReload()
      onToast('已移除策略记忆')
    } catch (err) {
      onToast(`删除失败: ${(err as Error).message}`)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="space-y-5">
      {/* 1. Five Specialized Growth Agents */}
      <div className="rounded-2xl border border-slate-200 bg-white p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <Sparkles className="h-4 w-4 text-indigo-600" />
              多角色专职增长 Agent
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              各角色围绕一手注册/活跃指标与策略库协同闭环，发现短板可自动接力下游推进
            </p>
          </div>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {AGENT_CARDS.map(({ role, title, desc, icon: Icon }) => (
            <div
              key={role}
              className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50/50 p-3"
            >
              <div>
                <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-900">
                  <Icon className="h-3.5 w-3.5 shrink-0 text-indigo-600" />
                  <span>{title}</span>
                </div>
                <p className="mt-1.5 text-[11px] leading-relaxed text-slate-500">{desc}</p>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={() => handleDispatchRole(role)}
                className="mt-3 inline-flex w-full items-center justify-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:border-indigo-300 hover:text-indigo-700 disabled:opacity-50"
              >
                <Play className="h-3 w-3" /> 派发执行
              </button>
            </div>
          ))}
        </div>
      </div>

      {/* 2. Live Bottleneck Diagnosis */}
      {bottlenecks.length > 0 && (
        <div className="rounded-2xl border border-amber-200 bg-amber-50/60 p-4">
          <div className="mb-2.5 flex items-center gap-1.5 text-xs font-semibold text-amber-900">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            实时漏斗诊断信号（基于一手数据自动识别）
          </div>
          <div className="space-y-2">
            {bottlenecks.map((b, idx) => (
              <div
                key={idx}
                className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-amber-200/70 bg-white px-3 py-2.5 text-xs"
              >
                <span className="text-slate-700">{b.signal}</span>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => handleDispatchRole(b.recommended_role, `针对漏斗诊断信号处理：${b.signal}`)}
                  className="shrink-0 rounded-md bg-indigo-600 px-2.5 py-1 text-[11px] font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  派发「{formatAgentRole(b.recommended_role)}」
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* 3. Growth Experiments Pool */}
      <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <FlaskConical className="h-4 w-4 text-indigo-600" />
              增长实验池
            </h2>
            <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  ['active', `进行中 (${activeExps.length})`],
                  ['proposed', `提案 (${proposedExps.length})`],
                  ['finished', `已结案 (${finishedExps.length})`],
                ] as [ExpFilter, string][]
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setExpFilter(k)}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    expFilter === k ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <button
            type="button"
            onClick={openNewExpModal}
            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white hover:bg-indigo-700"
          >
            <Plus className="h-3.5 w-3.5" /> 新建增长实验
          </button>
        </div>

        {visibleExps.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 p-8 text-center text-xs text-slate-400">
            当前分组暂无实验。点击「新建增长实验」或派发「策略与实验官」自动基于指标短板立项。
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {visibleExps.map((exp) => {
              const displayCurrent =
                exp.status === 'running' || exp.status === 'evaluating' || exp.status === 'proposed'
                  ? exp.live_metric_value
                  : exp.actual_value !== null
                    ? exp.actual_value
                    : exp.live_metric_value
              const barWidth = exp.progress_pct > 0 ? Math.max(4, Math.min(100, exp.progress_pct)) : 0
              const showDue = exp.is_due_for_eval && exp.status === 'running'
              return (
                <div
                  key={exp.id}
                  className="flex flex-col justify-between rounded-xl border border-slate-200 bg-slate-50/40 p-3.5"
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5 text-[11px]">
                          <span className="rounded bg-slate-200 px-1.5 py-0.5 font-mono font-semibold text-slate-700">
                            {exp.code}
                          </span>
                          <span className="rounded bg-indigo-50 px-1.5 py-0.5 font-medium text-indigo-700">
                            {formatAgentRole(exp.agent_role)}
                          </span>
                          {exp.strategy_tag && exp.strategy_tag !== 'general' && (
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-slate-600">
                              流派：{exp.strategy_tag}
                            </span>
                          )}
                        </div>
                        <h3 className="mt-1.5 text-sm font-semibold text-slate-900">{exp.title}</h3>
                      </div>
                      <span
                        className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          showDue
                            ? 'bg-amber-100 text-amber-800'
                            : EXP_STATUS_BADGE[exp.status] || 'bg-slate-100 text-slate-600'
                        }`}
                      >
                        {showDue ? '已到期待裁决' : formatExperimentStatus(exp.status)}
                        {exp.status === 'running' && !showDue && exp.days_remaining > 0
                          ? ` · 剩 ${exp.days_remaining} 天`
                          : ''}
                      </span>
                    </div>

                    <p className="text-xs leading-relaxed text-slate-600">
                      <span className="font-medium text-slate-700">假设：</span>
                      {exp.hypothesis}
                    </p>
                    {exp.execution_plan && (
                      <p className="text-xs leading-relaxed text-slate-500">
                        <span className="font-medium text-slate-600">打法：</span>
                        {exp.execution_plan}
                      </p>
                    )}

                    {/* Live Metric Progress */}
                    <div className="rounded-lg border border-slate-200/80 bg-white p-2.5">
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="font-medium text-slate-700">
                          绑定指标：{formatMetricKey(exp.target_metric)}
                        </span>
                        <span className="font-mono text-slate-600">
                          基线 {exp.baseline_value} → 实测{' '}
                          <strong className="text-indigo-700">{displayCurrent}</strong> / 目标 {exp.target_value}
                        </span>
                      </div>
                      <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                        <div
                          className={`h-full rounded-full transition-all ${
                            exp.status === 'won'
                              ? 'bg-emerald-500'
                              : exp.status === 'lost'
                                ? 'bg-rose-400'
                                : 'bg-indigo-600'
                          }`}
                          style={{ width: `${barWidth}%` }}
                        />
                      </div>
                    </div>

                    {exp.verdict_summary && (
                      <div className="rounded-lg bg-slate-100/80 px-2.5 py-2 text-[11px] text-slate-700">
                        <span className="font-semibold">复盘结论：</span>
                        {exp.verdict_summary}
                        {exp.next_mutation && (
                          <div className="mt-1 text-indigo-700">下轮变异：{exp.next_mutation}</div>
                        )}
                      </div>
                    )}
                  </div>

                  {/* Footer Actions */}
                  <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200/70 pt-2.5 text-[11px]">
                    <span className="text-slate-400">观察窗口 {exp.observation_days} 天</span>
                    <div className="flex flex-wrap items-center gap-1.5">
                      {exp.status === 'proposed' && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => handleStartExp(exp)}
                          className="inline-flex items-center gap-1 rounded-md bg-indigo-600 px-2.5 py-1 font-medium text-white hover:bg-indigo-700"
                        >
                          <Play className="h-3 w-3" /> 启动并派发
                        </button>
                      )}
                      {(exp.status === 'running' || exp.status === 'evaluating') && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => openEvalModal(exp)}
                          className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-2.5 py-1 font-medium text-white hover:bg-emerald-700"
                        >
                          <CheckCircle2 className="h-3 w-3" /> 数据裁决
                        </button>
                      )}
                      {exp.status !== 'proposed' && exp.status !== 'cancelled' && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => openMutateModal(exp)}
                          className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-1 font-medium text-indigo-700 hover:bg-indigo-100"
                        >
                          <GitBranch className="h-3 w-3" /> 变异下一轮
                        </button>
                      )}
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => handleDeleteExp(exp)}
                        className="rounded-md border border-rose-100 bg-white p-1 text-rose-500 hover:bg-rose-50"
                        title="删除实验"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>

      {/* 4. Strategy Playbook & Anti-Patterns Memory */}
      <div className="space-y-3 rounded-2xl border border-slate-200 bg-white p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <BookOpen className="h-4 w-4 text-indigo-600" />
              策略记忆库（Agent 启动前强制加载）
            </h2>
            <div className="inline-flex rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  ['winning_playbook', `有效打法 (${memories.filter((m) => m.memory_type === 'winning_playbook').length})`],
                  ['anti_pattern', `避坑教训 (${memories.filter((m) => m.memory_type === 'anti_pattern').length})`],
                  ['insight', `数据洞察 (${memories.filter((m) => m.memory_type === 'insight').length})`],
                ] as [StrategyMemoryType, string][]
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setMemTab(k)}
                  className={`rounded-md px-2.5 py-1 font-medium transition ${
                    memTab === k ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
          </div>
          <button
            type="button"
            onClick={() => {
              setNewMem((prev) => ({ ...prev, memory_type: memTab }))
              setShowNewMem(true)
            }}
            className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <Plus className="h-3.5 w-3.5" /> 沉淀策略
          </button>
        </div>

        {visibleMemories.length === 0 ? (
          <div className="rounded-xl border border-dashed border-slate-200 p-6 text-center text-xs text-slate-400">
            暂无「{formatMemoryType(memTab)}」记录。增长实验完成数据裁决后将自动沉淀至此，持续强化后续轮次策略。
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {visibleMemories.map((m) => (
              <div key={m.id} className="rounded-xl border border-slate-200 bg-slate-50/40 p-3 text-xs">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-1.5">
                    {m.memory_type === 'winning_playbook' ? (
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-600" />
                    ) : m.memory_type === 'anti_pattern' ? (
                      <ShieldAlert className="h-3.5 w-3.5 text-rose-500" />
                    ) : (
                      <Lightbulb className="h-3.5 w-3.5 text-amber-500" />
                    )}
                    <span className="font-semibold text-slate-900">{m.title}</span>
                  </div>
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => handleDeleteMem(m)}
                    className="rounded p-1 text-slate-400 hover:bg-rose-50 hover:text-rose-600"
                    title="移除"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
                <p className="mt-1.5 whitespace-pre-line leading-relaxed text-slate-600">{m.content}</p>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-400">
                  {m.strategy_tag && m.strategy_tag !== 'general' && (
                    <span className="rounded bg-slate-200/70 px-1.5 py-0.5 text-slate-600">{m.strategy_tag}</span>
                  )}
                  {m.source_experiment_code && <span>来源 {m.source_experiment_code}</span>}
                  {m.evidence && <span className="truncate">{m.evidence}</span>}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Modal: New Experiment */}
      {showNewExp && (
        <ModalFrame title="新建增长实验" maxWidthClass="max-w-lg" onClose={() => setShowNewExp(false)}>
          <form onSubmit={handleCreateExp} className="space-y-3">
            <input
              required
              placeholder="实验名称（如：小红书测「隐私锁屏」场景切口）"
              value={newExp.title}
              onChange={(e) => setNewExp({ ...newExp, title: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="grid grid-cols-2 gap-2">
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block">负责角色</span>
                <select
                  value={newExp.agent_role}
                  onChange={(e) => setNewExp({ ...newExp, agent_role: e.target.value as AgentRole })}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
                >
                  <option value="content">多策略内容分发</option>
                  <option value="cro">漏斗工程优化</option>
                  <option value="strategist">策略与实验官</option>
                  <option value="community">互动与口碑运营</option>
                  <option value="analyst">指标与归因分析</option>
                </select>
              </label>
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block">策略流派</span>
                <input
                  placeholder="如：场景痛点 / 平替对比"
                  value={newExp.strategy_tag}
                  onChange={(e) => setNewExp({ ...newExp, strategy_tag: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
                />
              </label>
            </div>
            <textarea
              required
              rows={2}
              placeholder="核心假设：如果我们做 X，预计观察期内将目标指标提升至 Y..."
              value={newExp.hypothesis}
              onChange={(e) => setNewExp({ ...newExp, hypothesis: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <textarea
              rows={2}
              placeholder="具体执行方案（可选）"
              value={newExp.execution_plan}
              onChange={(e) => setNewExp({ ...newExp, execution_plan: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="grid grid-cols-3 gap-2">
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block">绑定指标</span>
                <select
                  value={newExp.target_metric}
                  onChange={(e) => setNewExp({ ...newExp, target_metric: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
                >
                  <option value="registered_users">总注册用户</option>
                  <option value="new_users_7d">7日新增注册</option>
                  <option value="wau">7日活跃</option>
                  <option value="activated_users">已激活用户</option>
                  <option value="paid_users">付费用户</option>
                  <option value="stars">GitHub Stars</option>
                </select>
              </label>
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block">目标值</span>
                <input
                  type="number"
                  step="any"
                  min={1}
                  value={newExp.target_value}
                  onChange={(e) => setNewExp({ ...newExp, target_value: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
                />
              </label>
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block">观察天数</span>
                <input
                  type="number"
                  min={1}
                  max={90}
                  value={newExp.observation_days}
                  onChange={(e) => setNewExp({ ...newExp, observation_days: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
                />
              </label>
            </div>
            <div className="flex flex-wrap gap-4 text-xs text-slate-600">
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={newExp.start_now}
                  onChange={(e) => setNewExp({ ...newExp, start_now: e.target.checked })}
                />
                创建后立即启动观察窗口
              </label>
              {newExp.start_now && (
                <label className="flex items-center gap-1.5">
                  <input
                    type="checkbox"
                    checked={newExp.dispatch_agent}
                    onChange={(e) => setNewExp({ ...newExp, dispatch_agent: e.target.checked })}
                  />
                  同时派发给对应专职 Agent 执行
                </label>
              )}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewExp(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                创建实验
              </button>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: Evaluate Experiment */}
      {evalTarget && (
        <ModalFrame title={`数据裁决 · ${evalTarget.code}`} onClose={() => setEvalTarget(null)}>
          <form onSubmit={handleEvaluateExp} className="space-y-3">
            <div className="rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
              目标指标 <strong>{formatMetricKey(evalTarget.target_metric)}</strong>：基线{' '}
              <strong>{evalTarget.baseline_value}</strong> → 当前实时{' '}
              <strong className="text-indigo-700">{evalTarget.live_metric_value}</strong>（目标{' '}
              <strong>{evalTarget.target_value}</strong>）
            </div>
            <div className="inline-flex w-full rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  ['auto', '按实测自动判定'],
                  ['won', '标记有效'],
                  ['lost', '标记未达标'],
                ] as const
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setEvalForm({ ...evalForm, verdict: k })}
                  className={`flex-1 rounded-md py-1.5 font-medium transition ${
                    evalForm.verdict === k ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <label className="block text-xs text-slate-600">
              <span className="mb-1 block">手动指定实测值（可选，留空自动使用当前实时值 {evalTarget.live_metric_value}）</span>
              <input
                type="number"
                step="any"
                placeholder={`默认 ${evalTarget.live_metric_value}`}
                value={evalForm.actual_value}
                onChange={(e) => setEvalForm({ ...evalForm, actual_value: e.target.value })}
                className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
              />
            </label>
            <textarea
              rows={2}
              placeholder="复盘结论（留空将自动按指标变化生成）"
              value={evalForm.verdict_summary}
              onChange={(e) => setEvalForm({ ...evalForm, verdict_summary: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              placeholder="下一轮建议变异方向（可选）"
              value={evalForm.next_mutation}
              onChange={(e) => setEvalForm({ ...evalForm, next_mutation: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={evalForm.auto_record_memory}
                onChange={(e) => setEvalForm({ ...evalForm, auto_record_memory: e.target.checked })}
              />
              自动沉淀至策略记忆库（有效入「有效打法」，未达标入「避坑教训」）
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setEvalTarget(null)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-medium text-white hover:bg-emerald-700"
              >
                确认裁决
              </button>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: Mutate Experiment */}
      {mutateTarget && (
        <ModalFrame title={`衍生下一轮变异实验 · 基于 ${mutateTarget.code}`} onClose={() => setMutateTarget(null)}>
          <form onSubmit={handleMutateExp} className="space-y-3">
            <input
              required
              value={mutateForm.title}
              onChange={(e) => setMutateForm({ ...mutateForm, title: e.target.value })}
              placeholder="新实验标题"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="grid grid-cols-3 gap-2">
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block">新策略流派</span>
                <input
                  value={mutateForm.strategy_tag}
                  onChange={(e) => setMutateForm({ ...mutateForm, strategy_tag: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
                />
              </label>
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block">新目标值</span>
                <input
                  type="number"
                  step="any"
                  min={1}
                  value={mutateForm.target_value}
                  onChange={(e) => setMutateForm({ ...mutateForm, target_value: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
                />
              </label>
              <label className="block text-xs text-slate-600">
                <span className="mb-1 block">观察天数</span>
                <input
                  type="number"
                  min={1}
                  max={90}
                  value={mutateForm.observation_days}
                  onChange={(e) => setMutateForm({ ...mutateForm, observation_days: e.target.value })}
                  className="w-full rounded-lg border border-slate-200 px-2.5 py-2 text-base sm:text-sm"
                />
              </label>
            </div>
            <textarea
              required
              rows={2}
              value={mutateForm.hypothesis}
              onChange={(e) => setMutateForm({ ...mutateForm, hypothesis: e.target.value })}
              placeholder="新假设：规避上轮失败点，改为..."
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <textarea
              rows={2}
              value={mutateForm.execution_plan}
              onChange={(e) => setMutateForm({ ...mutateForm, execution_plan: e.target.value })}
              placeholder="新执行方案（可选）"
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <label className="flex items-center gap-2 text-xs text-slate-600">
              <input
                type="checkbox"
                checked={mutateForm.dispatch_agent}
                onChange={(e) => setMutateForm({ ...mutateForm, dispatch_agent: e.target.checked })}
              />
              启动后立即派发给「{formatAgentRole(mutateTarget.agent_role)}」执行
            </label>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setMutateTarget(null)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-700"
              >
                启动变异实验
              </button>
            </div>
          </form>
        </ModalFrame>
      )}

      {/* Modal: New Strategy Memory */}
      {showNewMem && (
        <ModalFrame title="沉淀策略记忆" onClose={() => setShowNewMem(false)}>
          <form onSubmit={handleCreateMem} className="space-y-3">
            <div className="inline-flex w-full rounded-lg bg-slate-100 p-0.5 text-xs">
              {(
                [
                  ['winning_playbook', '有效打法'],
                  ['anti_pattern', '避坑教训'],
                  ['insight', '数据洞察'],
                ] as [StrategyMemoryType, string][]
              ).map(([k, label]) => (
                <button
                  key={k}
                  type="button"
                  onClick={() => setNewMem({ ...newMem, memory_type: k })}
                  className={`flex-1 rounded-md py-1.5 font-medium transition ${
                    newMem.memory_type === k ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500'
                  }`}
                >
                  {label}
                </button>
              ))}
            </div>
            <input
              placeholder="策略标签（如：隐私场景 / 案例对比）"
              value={newMem.strategy_tag}
              onChange={(e) => setNewMem({ ...newMem, strategy_tag: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              required
              placeholder="标题（一句话总结规则或发现）"
              value={newMem.title}
              onChange={(e) => setNewMem({ ...newMem, title: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <textarea
              required
              rows={3}
              placeholder="详细打法、约束条件或避坑说明..."
              value={newMem.content}
              onChange={(e) => setNewMem({ ...newMem, content: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <input
              placeholder="数据证据（可选，如 7日注册 +6）"
              value={newMem.evidence}
              onChange={(e) => setNewMem({ ...newMem, evidence: e.target.value })}
              className="w-full rounded-lg border border-slate-200 px-3 py-2 text-base sm:text-sm"
            />
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={() => setShowNewMem(false)} className="rounded-lg border px-4 py-2 text-sm">
                取消
              </button>
              <button
                type="submit"
                disabled={busy}
                className="rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white hover:bg-slate-800"
              >
                保存策略
              </button>
            </div>
          </form>
        </ModalFrame>
      )}
    </div>
  )
}
