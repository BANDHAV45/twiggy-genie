FROM node:22-bookworm-slim AS web
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1 PORT=8000
WORKDIR /app
COPY requirements.txt requirements-postgres.txt ./
RUN python -m pip install -r requirements.txt -r requirements-postgres.txt
COPY backend ./backend
COPY data ./data
COPY scripts/bootstrap_deployment.py scripts/start.sh ./scripts/
COPY --from=web /build/frontend/dist ./frontend/dist
RUN useradd --create-home --uid 10001 genie \
    && mkdir -p /app/runtime \
    && chown -R genie:genie /app/runtime
USER genie
EXPOSE 8000
CMD ["sh", "scripts/start.sh"]
