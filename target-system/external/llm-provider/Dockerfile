FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim

WORKDIR /app
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_NO_DEV=1

COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-install-project
COPY src ./src
RUN uv sync --locked

EXPOSE 8090
# JSON 한 줄 로그(uvicorn 포함)와 JSON 접근 로그: python -m llm_provider (structured_logging.log_config)
CMD ["uv", "run", "--no-sync", "python", "-m", "llm_provider"]
