# Beacon — Multi-Project Autonomous Growth & Launch Control Plane

开源、轻量的**多项目自主推广与工程增长控制面**：把多个个人/开源项目的产品优化 PR 泳道、渠道冷却矩阵、GitHub 增长指标归因、社区反馈池，以及**飞书官方 WebSocket 长连接双向交互审批卡片**统一收敛到一个清爽的 Web 看板。

## 核心能力

- **两级页面架构（项目列表 ⇒ 项目详情看板）**：首页 `/` 展示多项目总览网格与全局待审批快审条，点击进入 `/projects/:slug` 查看专属项目看板（趋势图、工程/推广双泳道、审批中心、渠道冷却矩阵、反馈池、`facts.md` 唯一事实源）；
- **Authentik OIDC 统一登录 + 机器 Token**：内置标准 Authorization Code + PKCE 登录（`/auth/login` → `/auth/callback` → `/auth/logout`），同时配置 `OIDC_ISSUER` 与 `OIDC_CLIENT_ID` 即自动开启全站登录保护；支持 `OIDC_ALLOWED_USERS` 白名单与 `BEACON_API_TOKEN` 供自动化 Agent 免 OIDC 调用 API；
- **渠道冷却矩阵（防刷屏护栏）**：每个项目每个渠道独立冷却天数与已发帖链接记录，自动计算下次可发射时间；
- **飞书长连接双向审批 + Bark/钉钉强提醒**：内置飞书官方 `lark-oapi` WebSocket 长连接回调服务（无需公网回调域名/内网穿透），手机飞书点卡片按钮与 Web 看板实时同步、幂等防重入；
- **增长趋势与事件锚点**：自动采集 GitHub Stars / Forks / Issues / PRs 与官网健康探测，将发帖/发版事件标注在趋势曲线上；
- **复用已有基础设施**：后端基于 Python + `uv` + FastAPI + SQLAlchemy 2，通过 `DATABASE_URL` 直接接入共享 PostgreSQL（本地开发未配置时自动使用 SQLite），不自带冗余中间件容器。

## Authentik OIDC 接入

1. 在 Authentik 后台创建应用（Slug 设为 `beacon`，Provider 类型为 **OAuth2/OpenID Connect**，Client type 选 `Confidential`，Redirect URI 精确填写 `https://<your-domain>/auth/callback`，Scopes 勾选 `openid`、`email`、`profile`）。
2. 在 `.env` 中填入：
   ```bash
   PUBLIC_BASE_URL=https://<your-domain>
   OIDC_ISSUER=https://<your-authentik>/application/o/beacon/
   OIDC_CLIENT_ID=<client_id>
   OIDC_CLIENT_SECRET=<client_secret>
   OIDC_REDIRECT_URI=https://<your-domain>/auth/callback
   SESSION_SECRET=<random-long-secret>
   ```

## 快速开始

### 1. 配置环境变量

```bash
cp .env.example .env
# 按需填写 BEACON_PORT、DATABASE_URL 及飞书/Bark/钉钉通知配置
```

### 2. 启动后端（默认 `http://localhost:8720`）

```bash
cd backend
uv sync
uv run uvicorn app.main:app --host 0.0.0.0 --port 8720 --reload
```

### 3. 启动前端开发（默认 `http://localhost:5720`）或构建单进程托管

```bash
cd frontend
npm install
npm run dev      # 开发模式
# 或 npm run build 后直接由 FastAPI 8720 端口统一托管静态前端
```

### 4. 运行测试

```bash
cd backend
uv run pytest -v
```

## License

[MIT License](LICENSE)
