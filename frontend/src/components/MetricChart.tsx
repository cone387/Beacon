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

  return (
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
        <span>GitHub Stars 趋势（共 {data.length} 次采样）</span>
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
  )
}
