FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:0.12.10 /uv /uvx /bin/

WORKDIR /app

ENV UV_COMPILE_BYTECODE=1
ENV UV_LINK_MODE=copy
ARG GIT_SHA=
ENV GIT_SHA=${GIT_SHA}

COPY packages/python/neorvion_security /opt/neorvion_security
COPY services/platform/pyproject.toml ./
RUN python -c "from pathlib import Path; p=Path('pyproject.toml'); p.write_text(p.read_text().replace('../../packages/python/neorvion_security', '/opt/neorvion_security'))"
RUN uv sync --no-dev

COPY services/platform/alembic.ini ./
COPY services/platform/alembic ./alembic
COPY services/platform/app ./app

EXPOSE 8014

CMD ["uv", "run", "--no-dev", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8014", "--proxy-headers", "--forwarded-allow-ips=127.0.0.1"]
