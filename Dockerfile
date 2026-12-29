FROM node:20-alpine AS web-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci --registry=https://registry.npmmirror.com
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
WORKDIR /app
RUN pip install --no-cache-dir uv
COPY backend/pyproject.toml ./backend/
RUN cd backend && uv sync --no-dev
COPY backend/app ./backend/app
COPY --from=web-builder /app/frontend/dist ./frontend/dist
EXPOSE 8720
CMD ["sh", "-c", "cd backend && uv run uvicorn app.main:app --host 0.0.0.0 --port ${BEACON_PORT:-8720}"]
