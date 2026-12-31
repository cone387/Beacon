import { useCallback, useEffect, useState } from 'react'
import { BrowserRouter, Link, Navigate, Route, Routes } from 'react-router-dom'
import { Bell, BellOff, LogOut, Radio, User } from 'lucide-react'
import { api } from './api/client'
import { LoginGate } from './components/LoginGate'
import { NotificationSettingsModal } from './components/NotificationSettingsModal'
import { ProjectDetailPage } from './pages/ProjectDetailPage'
import { ProjectListPage } from './pages/ProjectListPage'
import type { AuthState, HealthInfo, NotificationSettings } from './types'

export default function App() {
  const [auth, setAuth] = useState<AuthState | null>(null)
  const [health, setHealth] = useState<HealthInfo | null>(null)
  const [notifySettings, setNotifySettings] = useState<NotificationSettings | null>(null)
  const [showNotifyModal, setShowNotifyModal] = useState(false)
  const [toast, setToast] = useState('')

  const authError = new URLSearchParams(window.location.search).get('auth_error') || ''

  const notifyToast = useCallback((msg: string) => {
    setToast(msg)
    setTimeout(() => setToast(''), 3200)
  }, [])

  const loadHealth = useCallback(async () => {
    try {
      const [h, ns] = await Promise.all([api.health(), api.getNotificationSettings().catch(() => null)])
      setHealth(h)
      if (ns) setNotifySettings(ns)
    } catch {
      // ignore transient health failure
    }
  }, [])

  const refreshAuth = useCallback(() => {
    api
      .authMe()
      .then((a) => {
        setAuth(a)
        if (!a.oidc_enabled || a.authenticated) {
          loadHealth()
        }
      })
      .catch(() => {
        setAuth({ oidc_enabled: false, authenticated: true, user: null, login_url: '/auth/login', logout_url: '/auth/logout' })
        loadHealth()
      })
  }, [loadHealth])

  useEffect(() => {
    refreshAuth()
  }, [refreshAuth])

  const handleLogout = async () => {
    if (auth?.user?.email) {
      localStorage.setItem('beacon_remembered_email', auth.user.email)
    }
    try {
      const res = await api.logout()
      if (res.end_session_url) {
        window.location.href = res.end_session_url
      } else {
        window.location.href = '/'
      }
    } catch {
      window.location.href = '/auth/logout'
    }
  }

  if (!auth) {
    return (
      <div className="flex min-h-[100dvh] items-center justify-center bg-slate-50 text-sm text-slate-400">
        正在初始化 Beacon...
      </div>
    )
  }

  if (auth.oidc_enabled && !auth.authenticated) {
    return <LoginGate loginUrl={auth.login_url} errorCode={authError} onAuthenticated={refreshAuth} />
  }

  return (
    <BrowserRouter>
      <div className="min-h-[100dvh] bg-slate-50 text-slate-900">
        <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/90 backdrop-blur">
          <div className="mx-auto flex h-14 max-w-6xl items-center justify-between px-4">
            <Link to="/" className="flex items-center gap-2.5">
              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
                <Radio className="h-4 w-4" />
              </div>
              <div>
                <div className="text-sm font-semibold tracking-tight">Beacon</div>
                <div className="hidden text-[11px] text-slate-500 sm:block">多项目推广与迭代工作台</div>
              </div>
            </Link>

            <div className="flex items-center gap-2.5">
              {(() => {
                const enabledCount = notifySettings
                  ? [notifySettings.feishu_enabled, notifySettings.bark_enabled, notifySettings.dingtalk_enabled].filter(Boolean).length
                  : 3
                return (
                  <button
                    type="button"
                    onClick={() => {
                      setShowNotifyModal(true)
                      api.getNotificationSettings().then(setNotifySettings).catch(() => undefined)
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium transition ${
                      enabledCount === 0
                        ? 'border-amber-200 bg-amber-50 text-amber-700 hover:bg-amber-100'
                        : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50 hover:text-slate-900'
                    }`}
                    title="管理飞书 / Bark / 钉钉通知开关"
                  >
                    {enabledCount === 0 ? <BellOff className="h-3.5 w-3.5" /> : <Bell className="h-3.5 w-3.5" />}
                    <span className="hidden sm:inline">{enabledCount === 0 ? '通知已静音' : `通知 ${enabledCount}/3`}</span>
                  </button>
                )
              })()}

              <span
                className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-xs font-medium ${
                  health?.feishu_bridge.connected ? 'bg-emerald-50 text-emerald-700' : 'bg-slate-100 text-slate-500'
                }`}
                title={
                  health?.feishu_bridge.has_error
                    ? '飞书长连接网关存在异常，请查看服务端日志'
                    : '飞书长连接交互卡片网关状态'
                }
              >
                <span
                  className={`h-2 w-2 rounded-full ${health?.feishu_bridge.connected ? 'bg-emerald-500' : 'bg-slate-400'}`}
                />
                <span className="hidden sm:inline">飞书长连接</span>
                {health?.feishu_bridge.connected ? '在线' : '离线'}
              </span>

              {auth.oidc_enabled && auth.user && (
                <div className="flex items-center gap-1.5 rounded-full border border-slate-200 bg-slate-50 pl-2.5 pr-1 py-1 text-xs">
                  <User className="h-3.5 w-3.5 text-slate-500" />
                  <span className="max-w-[100px] truncate font-medium text-slate-700">
                    {auth.user.name || auth.user.username}
                  </span>
                  <button
                    type="button"
                    onClick={handleLogout}
                    title="退出登录"
                    className="rounded-full p-1 text-slate-400 hover:bg-slate-200/70 hover:text-slate-700"
                  >
                    <LogOut className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>
          </div>
        </header>

        {toast && (
          <div className="fixed bottom-4 right-4 z-50 rounded-xl bg-slate-900 px-4 py-2.5 text-sm text-white shadow-lg">
            {toast}
          </div>
        )}

        <Routes>
          <Route path="/" element={<ProjectListPage onToast={notifyToast} onGlobalChange={loadHealth} />} />
          <Route path="/projects/:slug" element={<ProjectDetailPage onToast={notifyToast} onGlobalChange={loadHealth} />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>

        <NotificationSettingsModal
          open={showNotifyModal}
          settings={notifySettings}
          onClose={() => setShowNotifyModal(false)}
          onChange={setNotifySettings}
          onToast={notifyToast}
        />
      </div>
    </BrowserRouter>
  )
}
