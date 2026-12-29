FROM node:20-alpine AS web-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --registry=https://registry.npmmirror.com
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
ENV UV_DEFAULT_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
RUN pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple uv
COPY backend/pyproject.toml ./backend/
RUN cd backend && uv sync --no-dev --default-index https://pypi.tuna.tsinghua.edu.cn/simple
COPY backend/app ./backend/app
COPY --from=web-builder /app/frontend/dist ./frontend/dist
EXPOSE 8720
CMD ["sh", "-c", "cd backend && uv run --no-sync uvicorn app.main:app --host 0.0.0.0 --port ${BEACON_PORT:-8720} --proxy-headers --forwarded-allow-ips='*'"]
