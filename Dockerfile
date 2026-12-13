# Build from the project root so the frontend and backend are both available.

# Stage 1: build the frontend
FROM node:22-slim AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm test && npm run build

# Stage 2: backend runtime (Python + Chromium for PDF rendering)
FROM python:3.12-slim-bookworm AS web
WORKDIR /app
ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

COPY backend/requirements.txt /app/requirements.txt
COPY backend/voice-requirements.txt /app/voice-requirements.txt
RUN pip install --no-cache-dir -r requirements.txt playwright==1.55.0 \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 1000 app \
    && mkdir -p /data/letters \
    && chown -R app:app /data

COPY backend/ /app/
COPY deploy/aws/ /opt/cheppu-deploy/
COPY frontend/tests/quality-browser.py /opt/cheppu-deploy/test_quality.py
COPY frontend/tests/assistant-browser.py /opt/cheppu-deploy/test_assistant.py
COPY frontend/tests/live-chat-browser.py /opt/cheppu-deploy/test_live_chat.py
COPY --from=frontend /src/dist /frontend-dist

ENV FRONTEND_DIST=/frontend-dist \
    DB_PATH=/data/cheppu.db \
    PDF_DIR=/data/letters
VOLUME /data
EXPOSE 8741

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8741"]

# Default target retains the optional LiveKit worker used by the existing AWS deployment.
# Small HTTP/browser voice installations build --target web and omit this worker dependency set.
FROM web AS runtime
RUN pip install --no-cache-dir -r voice-requirements.txt playwright==1.55.0
