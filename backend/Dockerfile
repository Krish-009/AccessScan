# AccessScan API image (D39). Build context: backend/.
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PORT=8000

WORKDIR /app

# Exact versions first, in their own layer, so a code change doesn't reinstall them.
COPY requirements.lock ./
RUN pip install -r requirements.lock

# The package itself, without letting pip pull in anything the lock didn't pin.
COPY pyproject.toml ./
COPY src ./src
RUN pip install --no-deps . && rm -rf src

COPY alembic.ini ./
COPY migrations ./migrations

RUN useradd --create-home --uid 10001 app
USER app

EXPOSE 8000

# Migrate, then serve. `exec` makes uvicorn PID 1, so it receives the container's SIGTERM.
# --no-proxy-headers: uvicorn would otherwise rewrite the client address from
# X-Forwarded-For whenever the peer is 127.0.0.1. The app does that itself, trusting only
# TRUSTED_PROXY_HOPS proxies (D36).
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn accessscan.main:app --host 0.0.0.0 --port \"$PORT\" --no-proxy-headers --no-server-header"]
