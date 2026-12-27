FROM python:3.11-slim-trixie

WORKDIR /srv/studio/backend
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends gltfpack nodejs \
    && rm -rf /var/lib/apt/lists/*

# Runtime-only dependencies (tests/fakeredis excluded)
RUN pip install --no-cache-dir \
    "pillow" "boto3" "fastapi" "python-multipart" "uvicorn[standard]" "pydantic>=2" "pydantic-settings" "httpx" "redis"

COPY backend/app ./app
COPY backend/data/sffwiki_seed.json ./data/sffwiki_seed.json
COPY backend/data/asset_compat_rules.json ./data/asset_compat_rules.json
COPY dist /srv/studio/dist
RUN test -s /srv/studio/dist/motion/check.mjs \
    && grep -q '/build-studio/assets/' /srv/studio/dist/index.html

ENV STUDIO_STATIC_DIR=/srv/studio/dist \
    STUDIO_DB_PATH=/data/studio_builds.db

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
