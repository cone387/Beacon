import { useState } from 'react'
import { CheckCircle2, Send } from 'lucide-react'
import { api } from '../api/client'
import { ModalFrame } from './ModalFrame'
import type { NotificationSettings } from '../types'

interface Props {
  open: boolean
  settings: NotificationSettings | null
  onClose: () => void
  onChange: (next: NotificationSettings) => void
  onToast: (msg: string) => void
}

type ChannelToggleKey = 'feishu_enabled' | 'bark_enabled' | 'dingtalk_enabled'
type ChannelKey = 'feishu' | 'bark' | 'dingtalk'

const CHANNEL_NAME: Record<string, string> = {
  feishu: '飞书',
  bark: 'Bark',
  dingtalk: '钉钉',
}

const CHANNEL_ROWS: Array<{
  key: ChannelKey
  toggleKey: ChannelToggleKey
  configuredKey: 'feishu_configured' | 'bark_configured' | 'dingtalk_configured'
  title: string
  desc: string
}> = [
  {
    key: 'feishu',
    toggleKey: 'feishu_enabled',
    configuredKey: 'feishu_configured',
    title: '飞书交互卡片',
    desc: '发送可点击确认/接力按钮卡片（关闭后仅保留网页看板确认）',
  },
  {
    key: 'bark',
    toggleKey: 'bark_enabled',
    configuredKey: 'bark_configured',
    title: 'Bark 手机强提醒',
    desc: '手机端推送确认提醒与任务完成回执',
  },
  {
    key: 'dingtalk',
    toggleKey: 'dingtalk_enabled',
    configuredKey: 'dingtalk_configured',
    title: '钉钉工作通知',
    desc: '向钉钉群或企业应用同步提醒备份',
  },
]

export function NotificationSettingsModal({ open, settings, onClose, onChange, onToast }: Props) {
  const [savingKey, setSavingKey] = useState<string>('')
  const [testing, setTesting] = useState<string>('')

  if (!open) return null

  const handleToggle = async (field: keyof NotificationSettings, value: boolean) => {
    setSavingKey(field)
    try {
      const updated = await api.updateNotificationSettings({ [field]: value })
      onChange(updated)
      onToast('通知开关已更新并立即生效')
    } catch (e) {
      onToast(`更新失败: ${(e as Error).message}`)
    } finally {
      setSavingKey('')
    }
  }

  const handleTest = async (channel: ChannelKey | 'all') => {
    setTesting(channel)
    try {
      const res = await api.testNotification({ channel })
      const summary = res.results
        .map((r) => {
          const name = CHANNEL_NAME[r.channel] || r.channel
          const st = r.status === 'sent' ? '已发送' : r.status === 'disabled' ? '已关闭' : r.detail || '发送失败'
          return `${name}：${st}`
        })
        .join(' · ')
      onToast(summary || (res.ok ? '测试通知已发送' : '未发送任何渠道'))
    } catch (e) {
      onToast(`测试失败: ${(e as Error).message}`)
    } finally {
      setTesting('')
    }
  }

  return (
    <ModalFrame
      title="通知渠道开关"
      subtitle="实时生效，无需重启；自动化任务也会同步遵循此开关"
      maxWidthClass="max-w-lg"
      onClose={onClose}
    >
      {!settings ? (
        <div className="py-10 text-center text-xs text-slate-400">加载通知配置...</div>
      ) : (
        <div className="space-y-4">
          <div className="space-y-2.5">
            {CHANNEL_ROWS.map((row) => {
              const enabled = settings[row.toggleKey]
              const configured = settings[row.configuredKey]
              return (
                <div
                  key={row.key}
                  className="flex items-center justify-between gap-3 rounded-xl border border-slate-200/80 bg-slate-50/60 p-3"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="text-xs font-semibold text-slate-800">{row.title}</span>
                      <span
                        className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-medium ${
                          configured ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-200/80 text-slate-500'
                        }`}
                      >
                        {configured ? <CheckCircle2 className="h-2.5 w-2.5" /> : null}
                        {configured ? '已配凭证' : '未配凭证'}
                      </span>
                    </div>
                    <p className="mt-0.5 text-[11px] text-slate-500">{row.desc}</p>
                  </div>
                  <div className="flex shrink-0 items-center gap-2">
                    <button
                      type="button"
                      disabled={!configured || testing !== ''}
                      onClick={() => handleTest(row.key)}
                      className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-40"
                    >
                      {testing === row.key ? '发送中...' : '测试'}
                    </button>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={enabled}
                      disabled={savingKey === row.toggleKey}
                      onClick={() => handleToggle(row.toggleKey, !enabled)}
                      className={`relative inline-flex h-5 w-9 items-center rounded-full transition ${
                        enabled ? 'bg-indigo-600' : 'bg-slate-300'
                      } disabled:opacity-50`}
                    >
                      <span
                        className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow transition ${
                          enabled ? 'translate-x-4' : 'translate-x-0.5'
                        }`}
                      />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>

          <div className="rounded-xl border border-slate-200/80 p-3">
            <div className="mb-2 text-[11px] font-semibold text-slate-400">触发场景</div>
            <div className="space-y-2.5">
              {(
                [
                  ['notify_on_action_created', '新建确认或登录接力卡片时推送通知'],
                  ['notify_on_action_completed', '自动任务执行完成或失败时推送回执'],
                ] as const
              ).map(([field, label]) => {
                const val = settings[field]
                return (
                  <div key={field} className="flex items-center justify-between gap-2 text-xs text-slate-700">
                    <span>{label}</span>
                    <button
                      type="button"
                      role="switch"
                      aria-checked={val}
                      disabled={savingKey === field}
                      onClick={() => handleToggle(field, !val)}
                      className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition ${
                        val ? 'bg-indigo-600' : 'bg-slate-300'
                      } disabled:opacity-50`}
                    >
                      <span
                        className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow transition ${
                          val ? 'translate-x-4' : 'translate-x-0.5'
                        }`}
                      />
                    </button>
                  </div>
                )
              })}
            </div>
          </div>

          <div className="flex items-center justify-between pt-1">
            <button
              type="button"
              disabled={testing !== ''}
              onClick={() => handleTest('all')}
              className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
            >
              <Send className="h-3.5 w-3.5" />
              {testing === 'all' ? '测试中...' : '测试全部已开渠道'}
            </button>
            <button
              type="button"
              onClick={onClose}
              className="rounded-lg bg-slate-900 px-3.5 py-1.5 text-xs font-medium text-white hover:bg-slate-800"
            >
              完成
            </button>
          </div>
        </div>
      )}
    </ModalFrame>
  )
}
