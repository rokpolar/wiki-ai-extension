ARG RAG_PYTHON_BASE=python:3.11-slim-bookworm@sha256:ef56ae98435cc40d8a27020b0b32a9941515acd5840f0fba34858bb34dd362d1
FROM ${RAG_PYTHON_BASE} AS dependencies
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev \
    && rm -rf /var/lib/apt/lists/*
COPY backend/requirements.txt backend/requirements-lock.txt ./
RUN pip wheel --no-cache-dir --wheel-dir /wheels -r requirements.txt

FROM ${RAG_PYTHON_BASE}
ENV PYTHONPATH=/app/backend:/app \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=dependencies /wheels /wheels
COPY backend/requirements.txt backend/requirements-lock.txt ./
RUN pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt \
    && rm -rf /wheels \
    && groupadd --gid 10001 rag \
    && useradd --uid 10001 --gid 10001 --no-create-home rag \
    && install -d -m 0700 -o rag -g rag /srv/rag/index /srv/rag/sessions /srv/rag/usage
COPY backend/app ./backend/app
COPY backend/sffwiki_rag ./backend/sffwiki_rag
COPY shared ./shared
USER 10001:10001
