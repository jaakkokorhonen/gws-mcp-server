# ---------------------------------------------------------------------------
# Build stage
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS base

WORKDIR /app

# Install dependencies separately from source so Docker layer cache is
# invalidated only when requirements change, not on every code change.
COPY falko_mcp/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY falko_mcp/mcp_server.py .

# Cloud Run injects PORT at runtime. Default to 8080 to match Cloud Run
# conventions and to allow local Docker testing without extra flags.
ENV PORT=8080
EXPOSE 8080

CMD ["python", "mcp_server.py"]
