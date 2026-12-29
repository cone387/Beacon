# Beacon — Multi-Project Autonomous Growth & Launch Control Plane

开源、轻量的**多项目自主推广与工程增长控制面**：把多个个人/开源项目的产品优化 PR 泳道、渠道冷却矩阵、GitHub 增长指标归因、社区反馈池，以及**飞书官方 WebSocket 长连接双向交互审批卡片**统一收敛到一个清爽的 Web 看板。

## 核心能力

- **多项目统一纳管**：随时新增项目，按项目维护唯一事实源（`facts.md`）、工程优化与推广双泳道任务；
- **渠道冷却矩阵（防刷屏护栏）**：每个项目每个渠道独立冷却天数与已发帖链接记录，自动计算下次可发射时间；
- **飞书长连接双向审批 + Bark/钉钉强提醒**：内置飞书官方 `lark-oapi` WebSocket 长连接回调服务（无需公网回调域名/内网穿透），手机飞书点卡片按钮与 Web 看板实时同步、幂等防重入；
- **增长趋势与事件锚点**：自动采集 GitHub Stars / Forks / Issues / PRs 与官网健康探测，将发帖/发版事件标注在趋势曲线上；
- **复用到已有基础设施**：后端基于 Python + `uv` + FastAPI + SQLAlchemy 2，通过 `DATABASE_URL` 直接接入共享 PostgreSQL（本地开发未配置时自动使用 SQLite），不自带冗余中间件容器。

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
