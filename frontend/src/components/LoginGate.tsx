import { Lock, Radio } from 'lucide-react'

interface Props {
  loginUrl: string
  errorCode: string
}

const ERROR_TEXT: Record<string, string> = {
  oidc_callback_failed: '统一认证回调校验失败，请重试登录。',
  userinfo_failed: '无法读取用户信息，请确认 Authentik 应用已勾选 openid / email / profile 权限。',
  forbidden_user: '当前账号不在 Beacon 允许访问白名单内。',
}

export function LoginGate({ loginUrl, errorCode }: Props) {
  const nextPath = encodeURIComponent(window.location.pathname + window.location.search)
  const href = `${loginUrl}?next=${nextPath}`

  return (
    <div className="flex min-h-[100dvh] items-center justify-center bg-slate-50 px-4">
      <div className="w-full max-w-sm rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
        <div className="flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
            <Radio className="h-5 w-5" />
          </div>
          <div>
            <h1 className="text-lg font-bold tracking-tight text-slate-900">Beacon</h1>
            <p className="text-xs text-slate-500">多项目自主增长与发布控制面</p>
          </div>
        </div>

        <p className="mt-5 text-sm leading-relaxed text-slate-600">
          控制面已开启统一身份认证（Authentik OIDC），请使用授权账号登录后继续管理项目看板与飞书审批。
        </p>

        {errorCode && (
          <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
            {ERROR_TEXT[errorCode] || `登录异常：${errorCode}`}
          </div>
        )}

        <a
          href={href}
          className="mt-6 flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-4 py-3 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-700"
        >
          <Lock className="h-4 w-4" />
          使用统一账号登录（SSO）
        </a>
      </div>
    </div>
  )
}
