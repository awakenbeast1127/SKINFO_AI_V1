# Build from the application root (Northstar_11-a8570400883f1ed670aea90cb13a87be1bd0254e):
#   docker build -f backend/Dockerfile -t skinfo-backend .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000 \
    SKINFO_CATALOG_PATH=/app/shared/directions-catalog.json

RUN groupadd --system --gid 10001 skinfo \
    && useradd --system --uid 10001 --gid skinfo --no-create-home --shell /usr/sbin/nologin skinfo

WORKDIR /app/backend

COPY backend/requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY --chown=skinfo:skinfo backend/app ./app
COPY --chown=skinfo:skinfo shared/directions-catalog.json /app/shared/directions-catalog.json

# Defensive cleanup in case host bytecode was present in the build context.
RUN find /app -type d -name '__pycache__' -exec rm -rf {} + \
    && find /app -type f -name '*.py[cod]' -delete

USER skinfo

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c 'import os, urllib.request; urllib.request.urlopen("http://127.0.0.1:" + os.getenv("PORT", "8000") + "/api/v1/health", timeout=3)' || exit 1

CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
