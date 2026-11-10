# Embedding environment: Linux x86_64, CPU only.
#
# Exists because the dev machine is an Intel Mac and current torch ships no
# wheels for it (decision log, 2026-11-09). Everything else still runs on the
# host. The image holds only the dependency set; the repo itself is bind-mounted
# at /app by compose.yaml, so code edits need no rebuild — only a change to
# pyproject.toml or uv.lock does.

# Python version matches the host venv so both resolve the same uv.lock rows.
FROM python:3.12.13-slim-bookworm

# uv as a static binary from its official image, pinned to the host's version.
COPY --from=ghcr.io/astral-sh/uv:0.12.1 /uv /bin/uv

# The venv lives outside /app so the bind mount cannot shadow it, and the host's
# .venv (macOS binaries) is never touched from inside the container.
ENV UV_PROJECT_ENVIRONMENT=/opt/venv \
    UV_PYTHON_DOWNLOADS=never \
    UV_LINK_MODE=copy \
    PATH=/opt/venv/bin:$PATH \
    PYTHONPATH=/app/src \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /app

# --locked fails the build if uv.lock is stale against pyproject.toml, rather
# than silently re-resolving: the lockfile is a pin, not a suggestion.
# --no-install-project: the package comes from the bind mount via PYTHONPATH.
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --extra embed --extra dev --no-install-project
