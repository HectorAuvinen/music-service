FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.15 /uv /uvx /bin/
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 music && useradd --uid 10001 --gid 10001 --create-home music
WORKDIR /app
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev
COPY music_service ./music_service
RUN mkdir -p /data /published && chown 10001:10001 /data /published
USER 10001:10001
EXPOSE 8080 8081
CMD ["/app/.venv/bin/uvicorn", "music_service.main:app", "--host", "0.0.0.0", "--port", "8080"]
