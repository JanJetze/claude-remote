FROM python:3.12-slim
WORKDIR /app
RUN pip install --no-cache-dir mcp httpx
COPY ntfy_mcp/ /app/ntfy_mcp/
ENTRYPOINT ["python", "-m", "ntfy_mcp.server"]
