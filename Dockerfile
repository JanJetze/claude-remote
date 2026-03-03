FROM python:3.12-slim

WORKDIR /app
COPY pyproject.toml .
COPY src/ src/

RUN pip install --no-cache-dir . \
    && useradd -r -m appuser

USER appuser

EXPOSE 7778

ENTRYPOINT ["claude-remote"]
