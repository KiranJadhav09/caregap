FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.14.0 /uv /bin/uv
ENV UV_NO_DEV=1 UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1
WORKDIR /app

# Dependencies first, so code changes rebuild quickly
COPY pyproject.toml uv.lock README.md ./
RUN uv sync --locked --no-install-project
COPY src ./src
RUN uv sync --locked --no-editable

RUN useradd --create-home app && mkdir -p data results && chown app data results
USER app
# Mount ./data here after running `make data`
CMD ["sh", "-c", ".venv/bin/uvicorn caregap.app:app --host 0.0.0.0 --port ${PORT:-8000}"]
