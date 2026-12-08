# Stage 1: build the React UI (Vite writes to ../app/static, i.e. /build/app/static)
FROM node:22-alpine AS ui
WORKDIR /build/frontend
COPY frontend/package*.json ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY frontend/ ./
RUN mkdir -p /build/app/static && npm run build

# Stage 2: runtime
FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
WORKDIR /srv
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app
COPY --from=ui /build/app/static ./app/static
RUN useradd --system --uid 10001 appuser
USER appuser
# Cloud Run injects PORT. Gemini auth: Vertex AI via the service account
# (GOOGLE_GENAI_USE_VERTEXAI=TRUE set at deploy time). No keys in the image.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
