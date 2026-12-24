FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy
ARG GIT_SHA=
ENV GIT_SHA=${GIT_SHA}

COPY packages/python/neorvion_security /opt/neorvion_security
COPY packages/python/neorvion_observability /opt/neorvion_observability
COPY services/iam/pyproject.toml services/iam/uv.lock ./
RUN python -c "from pathlib import Path; t=Path('pyproject.toml').read_text().replace('../../packages/python/neorvion_security', '/opt/neorvion_security').replace('../../packages/python/neorvion_observability', '/opt/neorvion_observability'); Path('pyproject.toml').write_text(t)"
RUN uv sync --no-dev

COPY services/iam/alembic.ini ./
COPY services/iam/alembic ./alembic
COPY services/iam/app ./app

EXPOSE 8010

CMD ["uv", "run", "--no-dev", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8010", "--proxy-headers", "--forwarded-allow-ips=127.0.0.1"]
