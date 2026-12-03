# Single-container image for free hosting (Render.com): the backend also serves the dashboard.
# Build context: the HOSTLINK folder.
FROM node:22-alpine AS dashboard
WORKDIR /src
COPY dashboard/package.json dashboard/package-lock.json ./
RUN npm ci
COPY dashboard/ ./
RUN npm run build

FROM python:3.13-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    HOSTLINK_DASHBOARD_DIR=/app/dashboard \
    HOSTLINK_DATABASE_URL=sqlite+aiosqlite:////data/hostlink.db \
    HOSTLINK_FILE_STORAGE_DIR=/data/files
RUN useradd --create-home --uid 10001 hostlink
WORKDIR /app
COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/app ./app
COPY --from=dashboard /src/dist ./dashboard
RUN mkdir -p /data/files && chown -R hostlink /data
USER hostlink
# Render passes the port in $PORT. One worker: the live connection hub is in-process.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*' --workers 1"]
