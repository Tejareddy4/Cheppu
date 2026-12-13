# Build from the project root so the frontend and backend are both available.

# Stage 1: build the frontend
FROM node:22-slim AS frontend
WORKDIR /src
COPY frontend/ ./
RUN npm ci
RUN npm test && npm run build

# Stage 2: backend runtime (Python + Chromium for PDF rendering)
FROM mcr.microsoft.com/playwright/python:v1.55.0-noble
WORKDIR /app

COPY backend/requirements.txt /app/requirements.txt
COPY backend/voice-requirements.txt /app/voice-requirements.txt
RUN pip install --no-cache-dir -r voice-requirements.txt \
    && pip install --no-cache-dir playwright==1.55.0

COPY backend/ /app/
COPY deploy/aws/ /opt/cheppu-deploy/
COPY frontend/tests/quality-browser.py /opt/cheppu-deploy/test_quality.py
COPY frontend/tests/assistant-browser.py /opt/cheppu-deploy/test_assistant.py
COPY --from=frontend /src/dist /frontend-dist

ENV FRONTEND_DIST=/frontend-dist \
    DB_PATH=/data/cheppu.db \
    PDF_DIR=/data/letters
VOLUME /data
EXPOSE 8741

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8741"]
