import { useEffect, useState } from 'react'
import { ChevronDown, ChevronUp, Eye, EyeOff, Lock, Mail, Radio, ShieldCheck } from 'lucide-react'
import { api } from '../api/client'

interface Props {
  loginUrl: string
  errorCode: string
  onAuthenticated: () => void
}

type ViewMode = 'password' | 'otp' | 'register' | 'forgot' | 'mfa'

const EMAIL_STORAGE_KEY = 'beacon_remembered_email'

const ERROR_TEXT: Record<string, string> = {
  oidc_callback_failed: '统一认证回调校验失败，请重试登录。',
  userinfo_failed: '无法读取用户信息，请确认应用权限范围配置正确。',
  forbidden_user: '当前账号不在 Beacon 允许访问白名单内。',
}

function parseApiError(err: unknown): string {
  const raw = err instanceof Error ? err.message : String(err)
  try {
    const parsed = JSON.parse(raw)
    if (typeof parsed?.detail === 'string') return parsed.detail
  } catch {
    // plain text error
  }
  return raw || '请求失败，请稍后重试。'
}

export function LoginGate({ loginUrl, errorCode, onAuthenticated }: Props) {
  const [mode, setMode] = useState<ViewMode>('password')
  const [email, setEmail] = useState(() => localStorage.getItem(EMAIL_STORAGE_KEY) || '')
  const [password, setPassword] = useState('')
  const [name, setName] = useState('')
  const [showPassword, setShowPassword] = useState(false)

  // OTP / Register / MFA handles
  const [otpToken, setOtpToken] = useState('')
  const [registerToken, setRegisterToken] = useState('')
  const [mfaToken, setMfaToken] = useState('')
  const [code, setCode] = useState('')
  const [cooldown, setCooldown] = useState(0)

  const [showAdvanced, setShowAdvanced] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState(errorCode ? ERROR_TEXT[errorCode] || `登录异常：${errorCode}` : '')
  const [info, setInfo] = useState('')

  useEffect(() => {
    if (cooldown <= 0) return
    const timer = setTimeout(() => setCooldown((s) => Math.max(0, s - 1)), 1000)
    return () => clearTimeout(timer)
  }, [cooldown])

  const rememberEmail = (val: string) => {
    const cleaned = val.trim().toLowerCase()
    if (cleaned) localStorage.setItem(EMAIL_STORAGE_KEY, cleaned)
  }

  const handleEmailChange = (val: string) => {
    setEmail(val)
    if (otpToken) setOtpToken('')
    if (registerToken) setRegisterToken('')
    setCode('')
  }

  const handlePasswordChange = (val: string) => {
    setPassword(val)
    if (registerToken) setRegisterToken('')
  }

  const switchMode = (next: ViewMode) => {
    setMode(next)
    setError('')
    setInfo('')
    setCode('')
  }

  const handlePasswordLogin = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    setInfo('')
    try {
      rememberEmail(email)
      const res = await api.passwordLogin({ email, password })
      if (res.mfaRequired && res.mfaToken) {
        setMfaToken(res.mfaToken)
        setMode('mfa')
        setInfo('该账号已开启两步验证，请输入验证器 6 位动态码或备用码。')
        return
      }
      onAuthenticated()
    } catch (err) {
      setError(parseApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const handleMfaVerify = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      await api.mfaVerify({ mfaToken, code })
      onAuthenticated()
    } catch (err) {
      setError(parseApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const handleSendOtp = async () => {
    setBusy(true)
    setError('')
    setInfo('')
    try {
      rememberEmail(email)
      const res = await api.sendLoginOtp({ email })
      setOtpToken(res.otpToken)
      setCooldown(res.cooldownSeconds || 60)
      setInfo('6 位登录验证码已发送至你的邮箱，10 分钟内有效。')
    } catch (err) {
      setError(parseApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const handleVerifyOtp = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!otpToken) {
      await handleSendOtp()
      return
    }
    setBusy(true)
    setError('')
    try {
      await api.verifyLoginOtp({ otpToken, code })
      onAuthenticated()
    } catch (err) {
      setError(parseApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const handleSendRegisterOtp = async () => {
    setBusy(true)
    setError('')
    setInfo('')
    try {
      rememberEmail(email)
      const res = await api.register({ email, name, password })
      if (res.verificationMethod === 'otp' && res.registerToken) {
        setRegisterToken(res.registerToken)
        setCooldown(res.cooldownSeconds || 60)
        setInfo(res.message)
      } else {
        setInfo(res.message)
        if (!res.requiresEmailVerification) {
          setMode('password')
        }
      }
    } catch (err) {
      setError(parseApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const handleVerifyRegister = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!registerToken) {
      await handleSendRegisterOtp()
      return
    }
    setBusy(true)
    setError('')
    try {
      await api.verifyRegister({ registerToken, code })
      onAuthenticated()
    } catch (err) {
      setError(parseApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const handleForgotPassword = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    setInfo('')
    try {
      rememberEmail(email)
      const res = await api.forgotPassword({ email })
      setInfo(res.message)
    } catch (err) {
      setError(parseApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const nextPath = encodeURIComponent(window.location.pathname + window.location.search)
  const ssoHref = `${loginUrl}?next=${nextPath}`

  return (
    <div className="flex min-h-[100dvh] items-center justify-center bg-slate-50 px-4 py-8">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-sm sm:p-7">
        {/* Brand */}
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
            <Radio className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-slate-900">Beacon</h1>
            <p className="text-xs text-slate-500">多项目自主增长与发布控制面</p>
          </div>
        </div>

        {/* Dual Tabs for Primary Login Modes */}
        {(mode === 'password' || mode === 'otp') && (
          <div className="mt-6 grid grid-cols-2 rounded-xl bg-slate-100 p-1 text-xs font-medium">
            <button
              type="button"
              onClick={() => switchMode('password')}
              className={`rounded-lg py-2 transition ${
                mode === 'password' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              账号密码登录
            </button>
            <button
              type="button"
              onClick={() => switchMode('otp')}
              className={`rounded-lg py-2 transition ${
                mode === 'otp' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-500 hover:text-slate-800'
              }`}
            >
              验证码登录
            </button>
          </div>
        )}

        {mode === 'register' && (
          <div className="mt-5 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">注册 Beacon 账号</h2>
            <button type="button" onClick={() => switchMode('password')} className="text-xs text-indigo-600 hover:underline">
              返回登录
            </button>
          </div>
        )}

        {mode === 'forgot' && (
          <div className="mt-5 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">找回密码</h2>
            <button type="button" onClick={() => switchMode('password')} className="text-xs text-indigo-600 hover:underline">
              返回登录
            </button>
          </div>
        )}

        {mode === 'mfa' && (
          <div className="mt-5 flex items-center justify-between">
            <h2 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <ShieldCheck className="h-4 w-4 text-indigo-600" />
              两步验证
            </h2>
            <button type="button" onClick={() => switchMode('password')} className="text-xs text-indigo-600 hover:underline">
              重新登录
            </button>
          </div>
        )}

        {error && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
            {error}
          </div>
        )}
        {info && (
          <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-xs text-emerald-700">
            {info}
          </div>
        )}

        {/* Mode 1: Password Login */}
        {mode === 'password' && (
          <form onSubmit={handlePasswordLogin} className="mt-5 space-y-3.5">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">邮箱</label>
              <div className="relative">
                <Mail className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  required
                  type="email"
                  autoComplete="username"
                  placeholder="you@cone387.top"
                  value={email}
                  onChange={(e) => handleEmailChange(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 py-2.5 pl-9 pr-3 focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">密码</label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                <input
                  required
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="current-password"
                  placeholder="请输入密码"
                  value={password}
                  onChange={(e) => handlePasswordChange(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 py-2.5 pl-9 pr-10 focus:border-indigo-500 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? '隐藏密码' : '显示密码'}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:text-slate-700"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl bg-indigo-600 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
            >
              {busy ? '登录中...' : '登录'}
            </button>
          </form>
        )}

        {/* Mode 2: 6-digit Email OTP Login */}
        {mode === 'otp' && (
          <form onSubmit={handleVerifyOtp} className="mt-5 space-y-3.5">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">邮箱</label>
              <div className="flex gap-2">
                <input
                  required
                  type="email"
                  autoComplete="username"
                  placeholder="you@cone387.top"
                  value={email}
                  onChange={(e) => handleEmailChange(e.target.value)}
                  className="min-w-0 flex-1 rounded-xl border border-slate-200 px-3 py-2.5 focus:border-indigo-500 focus:outline-none"
                />
                <button
                  type="button"
                  disabled={busy || cooldown > 0 || !email.trim()}
                  onClick={handleSendOtp}
                  className="shrink-0 rounded-xl border border-indigo-200 bg-indigo-50 px-3 py-2.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50"
                >
                  {cooldown > 0 ? `${cooldown}s` : otpToken ? '重新获取' : '获取验证码'}
                </button>
              </div>
            </div>
            {otpToken && (
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">6 位邮箱验证码</label>
                <input
                  required
                  inputMode="numeric"
                  maxLength={6}
                  autoComplete="one-time-code"
                  placeholder="请输入 6 位数字验证码"
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2.5 font-mono tracking-widest focus:border-indigo-500 focus:outline-none"
                />
              </div>
            )}
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl bg-indigo-600 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
            >
              {busy ? '处理中...' : otpToken ? '验证并登录' : '获取验证码'}
            </button>
          </form>
        )}

        {/* Mode 3: In-app 6-digit OTP Registration */}
        {mode === 'register' && (
          <form onSubmit={handleVerifyRegister} className="mt-5 space-y-3.5">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">邮箱</label>
              <input
                required
                type="email"
                autoComplete="email"
                placeholder="you@cone387.top"
                value={email}
                onChange={(e) => handleEmailChange(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2.5 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">昵称（可选）</label>
              <input
                type="text"
                autoComplete="name"
                placeholder="用于界面展示"
                value={name}
                onChange={(e) => setName(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2.5 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">密码（至少 8 位）</label>
              <div className="relative">
                <input
                  required
                  minLength={8}
                  type={showPassword ? 'text' : 'password'}
                  autoComplete="new-password"
                  placeholder="至少 8 位，建议含字母和数字"
                  value={password}
                  onChange={(e) => handlePasswordChange(e.target.value)}
                  className="w-full rounded-xl border border-slate-200 py-2.5 pl-3 pr-10 focus:border-indigo-500 focus:outline-none"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? '隐藏密码' : '显示密码'}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-md p-1 text-slate-400 hover:text-slate-700"
                >
                  {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>
            {registerToken && (
              <div>
                <div className="mb-1 flex items-center justify-between text-xs">
                  <label className="font-medium text-slate-600">6 位注册验证码</label>
                  <button
                    type="button"
                    disabled={busy || cooldown > 0}
                    onClick={handleSendRegisterOtp}
                    className="text-indigo-600 hover:underline disabled:text-slate-400"
                  >
                    {cooldown > 0 ? `${cooldown}s 后重发` : '重新发送'}
                  </button>
                </div>
                <input
                  required
                  inputMode="numeric"
                  maxLength={6}
                  autoComplete="one-time-code"
                  placeholder="输入邮箱收到的 6 位验证码"
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  className="w-full rounded-xl border border-slate-200 px-3 py-2.5 font-mono tracking-widest focus:border-indigo-500 focus:outline-none"
                />
              </div>
            )}
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl bg-indigo-600 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
            >
              {busy ? '处理中...' : registerToken ? '完成注册并登录' : '获取验证码'}
            </button>
          </form>
        )}

        {/* Mode 4: Forgot Password */}
        {mode === 'forgot' && (
          <form onSubmit={handleForgotPassword} className="mt-5 space-y-3.5">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">注册邮箱</label>
              <input
                required
                type="email"
                autoComplete="email"
                placeholder="you@cone387.top"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="w-full rounded-xl border border-slate-200 px-3 py-2.5 focus:border-indigo-500 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl bg-indigo-600 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
            >
              {busy ? '发送中...' : '发送重置密码邮件'}
            </button>
          </form>
        )}

        {/* Mode 5: MFA Verify */}
        {mode === 'mfa' && (
          <form onSubmit={handleMfaVerify} className="mt-5 space-y-3.5">
            <input
              required
              autoComplete="one-time-code"
              placeholder="输入 6 位动态码或备用恢复码"
              value={code}
              onChange={(e) => setCode(e.target.value)}
              className="w-full rounded-xl border border-slate-200 px-3 py-2.5 font-mono tracking-widest focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="submit"
              disabled={busy}
              className="w-full rounded-xl bg-indigo-600 py-2.5 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
            >
              {busy ? '验证中...' : '确认并登录'}
            </button>
          </form>
        )}

        {/* Secondary Links Footer */}
        <div className="mt-5 flex items-center justify-center gap-3 border-t border-slate-100 pt-4 text-xs text-slate-500">
          <button type="button" onClick={() => switchMode('register')} className="hover:text-slate-800">
            注册账号
          </button>
          <span>·</span>
          <button type="button" onClick={() => switchMode('forgot')} className="hover:text-slate-800">
            忘记密码
          </button>
          <span>·</span>
          <button
            type="button"
            onClick={() => setShowAdvanced((v) => !v)}
            className="inline-flex items-center gap-0.5 hover:text-slate-800"
          >
            高级选项
            {showAdvanced ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          </button>
        </div>

        {showAdvanced && (
          <div className="mt-3 rounded-xl border border-slate-100 bg-slate-50 p-3 text-center">
            <a
              href={ssoHref}
              className="inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100"
            >
              使用浏览器 SSO 登录（兜底）
            </a>
          </div>
        )}
      </div>
    </div>
  )
}
