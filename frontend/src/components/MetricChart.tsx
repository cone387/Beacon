import type { MetricSnapshot } from '../types'

interface Props {
  data: MetricSnapshot[]
}

export function MetricChart({ data }: Props) {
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
  const maxStars = Math.max(5, ...data.map((d) => d.stars))
  const minStars = Math.min(0, ...data.map((d) => d.stars))
  const span = Math.max(1, maxStars - minStars)

  const points = data.map((d, i) => {
    const x = data.length === 1 ? width / 2 : padX + (i / (data.length - 1)) * (width - padX * 2)
    const y = height - padY - ((d.stars - minStars) / span) * (height - padY * 2)
    return { x, y, d }
  })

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
  const bizEntries = Object.entries(extra).filter(([k]) => k.startsWith('biz_'))

  const extraChips: Array<{ label: string; value: string; tone?: string }> = []
  if (typeof extra.gh_views_14d === 'number') {
    extraChips.push({
      label: 'GitHub 14d 浏览 / 访客',
      value: `${extra.gh_views_14d} / ${Number(extra.gh_unique_visitors_14d || 0)} UV`,
    })
  }
  if (typeof extra.gh_clones_14d === 'number') {
    extraChips.push({
      label: '14d Clones',
      value: `${extra.gh_clones_14d} (${Number(extra.gh_unique_cloners_14d || 0)} 人)`,
    })
  }
  if (typeof extra.docker_pulls === 'number') {
    extraChips.push({ label: 'Docker Pulls', value: String(extra.docker_pulls) })
  }
  if (typeof extra.release_downloads_total === 'number') {
    extraChips.push({
      label: extra.latest_release_tag ? `Release (${String(extra.latest_release_tag)})` : 'Release 下载',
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
      <div className="w-full overflow-x-auto">
        <svg viewBox={`0 0 ${width} ${height}`} className="h-40 w-full min-w-[360px]">
          <defs>
            <linearGradient id="beaconStarFill" x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="#4F46E5" stopOpacity="0.22" />
              <stop offset="100%" stopColor="#4F46E5" stopOpacity="0.01" />
            </linearGradient>
          </defs>
          <line x1={padX} y1={height - padY} x2={width - padX} y2={height - padY} stroke="#E2E8F0" strokeWidth="1" />
          <line x1={padX} y1={padY} x2={width - padX} y2={padY} stroke="#F1F5F9" strokeDasharray="4 4" strokeWidth="1" />
          {area && <polygon points={area} fill="url(#beaconStarFill)" />}
          {points.length > 1 && (
            <polyline fill="none" stroke="#4F46E5" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" points={polyline} />
          )}
          {points.map(({ x, y, d }) => (
            <g key={d.id}>
              <circle
                cx={x}
                cy={y}
                r={d.event_note ? 5.5 : 4}
                fill={d.event_note ? '#F59E0B' : '#4F46E5'}
                stroke="#FFFFFF"
                strokeWidth="2"
              >
                <title>{`${new Date(d.recorded_at).toLocaleString()} · ★ ${d.stars}${d.event_note ? ` · ${d.event_note}` : ''}`}</title>
              </circle>
              <text x={x} y={y - 9} textAnchor="middle" className="fill-slate-500 text-[10px] font-medium">
                {d.stars}
              </text>
            </g>
          ))}
        </svg>
        <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
          <span>
            GitHub Stars 趋势（共 {data.length} 次采样 · Forks {latest.forks} · Open Issues {latest.open_issues} · Open PRs{' '}
            {latest.open_prs}）
          </span>
          <span className="flex items-center gap-3">
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-indigo-600" />常规采样
            </span>
            <span className="inline-flex items-center gap-1">
              <span className="h-2 w-2 rounded-full bg-amber-500" />推广/发版事件锚点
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
              <span className="font-medium text-slate-600">Top 引流来源（14d）：</span>
              {topReferrers.map((ref) => (
                <span key={ref.referrer} className="rounded-full bg-indigo-50 px-2 py-0.5 text-indigo-700">
                  {ref.referrer} ({ref.uniques} UV)
                </span>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
