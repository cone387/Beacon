import { useEffect, useRef, useState } from 'react'
import type { MetricSnapshot } from '../types'

type ChartSeriesKey = 'registered_users' | 'wau' | 'activated_users' | 'paid_users' | 'stars'

const SERIES_META: Record<ChartSeriesKey, { label: string; color: string }> = {
  registered_users: { label: '注册用户', color: '#4F46E5' },
  wau: { label: '7日活跃', color: '#0EA5E9' },
  activated_users: { label: '已激活', color: '#10B981' },
  paid_users: { label: '付费用户', color: '#F59E0B' },
  stars: { label: 'GitHub Stars', color: '#6366F1' },
}

interface Props {
  data: MetricSnapshot[]
  defaultMetric?: string
}

function resolveDefaultSeries(data: MetricSnapshot[], defaultMetric?: string): ChartSeriesKey {
  const validKeys = Object.keys(SERIES_META) as ChartSeriesKey[]
  if (defaultMetric && validKeys.includes(defaultMetric as ChartSeriesKey)) {
    const k = defaultMetric as ChartSeriesKey
    if (data.some((d) => Number(d[k] || 0) > 0) || k === 'stars') {
      return k
    }
  }
  if (data.some((d) => (d.registered_users || 0) > 0)) return 'registered_users'
  return 'stars'
}

export function MetricChart({ data, defaultMetric }: Props) {
  const [series, setSeries] = useState<ChartSeriesKey>(() => resolveDefaultSeries(data, defaultMetric))
  const userPickedRef = useRef(false)

  useEffect(() => {
    if (!userPickedRef.current) {
      setSeries(resolveDefaultSeries(data, defaultMetric))
    }
  }, [defaultMetric, data])

  if (data.length === 0) {
    return (
      <div className="flex h-40 items-center justify-center rounded-xl border border-dashed border-slate-200 text-sm text-slate-400">
        暂无指标快照，点击右上角「采集指标」立即记录首条基线
      </div>
    )
  }

  const width = 640
  const height = 160
  const padX = 28
  const padY = 20
  const values = data.map((d) => Number(d[series] || 0))
  const maxVal = Math.max(5, ...values)
  const minVal = Math.min(0, ...values)
  const span = Math.max(1, maxVal - minVal)
  const activeMeta = SERIES_META[series]

  const points = data.map((d, i) => {
    const val = Number(d[series] || 0)
    const x = data.length === 1 ? width / 2 : padX + (i / (data.length - 1)) * (width - padX * 2)
    const y = height - padY - ((val - minVal) / span) * (height - padY * 2)
    return { x, y, val, d, idx: i }
  })

  const labelIndices = new Set<number>()
  if (points.length > 0) {
    const lastIdx = points.length - 1
    const lastX = points[lastIdx].x
    let prevLabelX = -Infinity
    points.forEach((p, idx) => {
      if (idx === lastIdx) {
        labelIndices.add(idx)
        return
      }
      if (idx === 0) {
        labelIndices.add(idx)
        prevLabelX = p.x
        return
      }
      if (p.x - prevLabelX >= 38 && lastX - p.x >= 32) {
        labelIndices.add(idx)
        prevLabelX = p.x
      }
    })
  }
  const polyline = points.map((p) => `${p.x.toFixed(1)},${p.y.toFixed(1)}`).join(' ')
  const area =
    points.length > 1
      ? `${points[0].x},${height - padY} ${polyline} ${points[points.length - 1].x},${height - padY}`
      : ''

  const latest = data[data.length - 1]
  const extra = (latest?.extra_metrics || {}) as Record<string, unknown>
  const topReferrers = Array.isArray(extra.gh_top_referrers)
    ? (extra.gh_top_referrers as Array<{ referrer: string; count: number; uniques: number }>)
    : []
  const bizEntries = Object.entries(extra).filter(([k, v]) => {
    if (!k.startsWith('biz_')) return false
    if (typeof v === 'number' && v === 0) return false
    if (typeof v === 'string' && (!v.trim() || v.trim() === '0')) return false
    return true
  })

  const extraChips: Array<{ label: string; value: string; tone?: string }> = []
  if (latest.new_users_7d > 0) {
    extraChips.push({ label: '7日新增注册', value: `+${latest.new_users_7d}`, tone: 'text-emerald-700' })
  }
  if (latest.dau > 0) {
    extraChips.push({ label: '日活', value: String(latest.dau) })
  }
  if (latest.core_actions_7d > 0) {
    extraChips.push({ label: '7日核心产出', value: String(latest.core_actions_7d) })
  }
  if (typeof extra.gh_views_14d === 'number' && extra.gh_views_14d > 0) {
    extraChips.push({
      label: 'GitHub 14日访客',
      value: `${extra.gh_views_14d} 浏览 / ${Number(extra.gh_unique_visitors_14d || 0)} 人`,
    })
  }
  if (typeof extra.docker_pulls === 'number' && extra.docker_pulls > 0) {
    extraChips.push({ label: 'Docker 拉取', value: String(extra.docker_pulls) })
  }
  if (typeof extra.release_downloads_total === 'number' && extra.release_downloads_total > 0) {
    extraChips.push({
      label: extra.latest_release_tag ? `版本 ${String(extra.latest_release_tag)}` : '版本下载',
      value: `${extra.release_downloads_total} 次`,
    })
  }
  if (typeof extra.ssl_days_left === 'number') {
    const days = extra.ssl_days_left
    extraChips.push({
      label: 'SSL 证书剩余',
      value: `${days} 天`,
      tone: days < 15 ? 'text-rose-600' : 'text-emerald-700',
    })
  }
  for (const [k, v] of bizEntries) {
    extraChips.push({ label: k.replace(/^biz_/, ''), value: String(v) })
  }

  return (
    <div className="w-full space-y-3">
      {/* Segmented Metric Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex flex-wrap rounded-lg bg-slate-100 p-0.5 text-xs">
          {(Object.keys(SERIES_META) as ChartSeriesKey[]).map((key) => {
            const active = series === key
            return (
              <button
                key={key}
                type="button"
                onClick={() => {
                  userPickedRef.current = true
                  setSeries(key)
                }}
                className={`rounded-md px-2.5 py-1 font-medium transition ${
                  active ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                {SERIES_META[key].label}
              </button>
            )
          })}
        </div>
        <div className="text-xs text-slate-500">
          当前 {activeMeta.label}：<span className="font-semibold text-slate-900">{Number(latest[series] || 0)}</span>
        </div>
      </div>

      <div className="w-full overflow-x-auto">
        <svg viewBox={`0 0 ${width} ${height}`} className="h-40 w-full min-w-[360px]">
          <defs>
            <linearGradient id="beaconMetricFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor={activeMeta.color} stopOpacity="0.22" />
              <stop offset="100%" stopColor={activeMeta.color} stopOpacity="0.01" />
            </linearGradient>
          </defs>
          <line x1={padX} y1={height - padY} x2={width - padX} y2={height - padY} stroke="#E2E8F0" strokeWidth="1" />
          <line x1={padX} y1={padY} x2={width - padX} y2={padY} stroke="#F1F5F9" strokeDasharray="4 4" strokeWidth="1" />
          {area && <polygon points={area} fill="url(#beaconMetricFill)" />}
          {points.length > 1 && (
            <polyline
              fill="none"
              stroke={activeMeta.color}
              strokeWidth="2.5"
              strokeLinecap="round"
              strokeLinejoin="round"
              points={polyline}
            />
          )}
          {points.map(({ x, y, val, d, idx }) => {
            const showLabel = labelIndices.has(idx)
            return (
              <g key={d.id}>
                <circle
                  cx={x}
                  cy={y}
                  r={d.event_note ? 5.5 : 4}
                  fill={d.event_note ? '#F59E0B' : activeMeta.color}
                  stroke="#FFFFFF"
                  strokeWidth="2"
                >
                  <title>{`${new Date(d.recorded_at).toLocaleString()} · ${activeMeta.label} ${val}${d.event_note ? ` · ${d.event_note}` : ''}`}</title>
                </circle>
                {showLabel && (
                  <text x={x} y={y - 9} textAnchor="middle" className="fill-slate-500 text-[10px] font-medium">
                    {val}
                  </text>
                )}
              </g>
            )
          })}
        </svg>
        <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
          <span>
            {activeMeta.label}趋势（最近 {data.length} 次记录 · Stars {latest.stars} · 待处理 Issues {latest.open_issues}）
          </span>
          <span className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full" style={{ backgroundColor: activeMeta.color }} />
              常规记录
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-amber-500" />
              发帖/发版节点
            </span>
          </span>
        </div>
      </div>

      {(extraChips.length > 0 || topReferrers.length > 0) && (
        <div className="space-y-2 border-t border-slate-100 pt-3">
          {extraChips.length > 0 && (
            <div className="flex flex-wrap gap-2">
              {extraChips.map((chip) => (
                <div key={chip.label} className="rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-1.5 text-xs">
                  <span className="text-slate-400">{chip.label}：</span>
                  <span className={`font-semibold ${chip.tone || 'text-slate-800'}`}>{chip.value}</span>
                </div>
              ))}
            </div>
          )}
          {topReferrers.length > 0 && (
            <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500">
              <span className="font-medium text-slate-600">近 14 日引流来源：</span>
              {topReferrers.map((ref) => (
                <span key={ref.referrer} className="rounded-full bg-indigo-50 px-2 py-0.5 text-indigo-700">
                  {ref.referrer} ({ref.uniques} 人)
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
