# Build from the project root so the frontend and backend are both available.

# Stage 1: build the frontend
FROM node:20-slim AS frontend
WORKDIR /src
COPY frontend/ ./
RUN npm ci || npm install
RUN npm run build

# Stage 2: backend runtime (Python + Chromium for PDF rendering)
FROM mcr.microsoft.com/playwright/python:v1.55.0-jammy
WORKDIR /app

COPY backend/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r requirements.txt \
    && pip install --no-cache-dir playwright==1.55.0

COPY backend/ /app/
COPY --from=frontend /src/dist /frontend-dist

ENV FRONTEND_DIST=/frontend-dist \
    DB_PATH=/data/cheppu.db \
    PDF_DIR=/data/letters
VOLUME /data
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
