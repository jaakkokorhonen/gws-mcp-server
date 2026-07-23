FROM python:3.12-slim

WORKDIR /app

# Install dependencies first for layer caching
COPY falko_mcp/requirements.txt ./requirements-base.txt
COPY cloud_run/requirements.txt ./requirements-cloud.txt
RUN pip install --no-cache-dir -r requirements-base.txt -r requirements-cloud.txt

# Copy application code
COPY falko_mcp/mcp_server.py .
COPY cloud_run/auth.py .

# Cloud Run injects PORT env var (default 8080)
ENV PORT=8080
EXPOSE 8080

# Run in SSE mode — see mcp_server.py __main__ block
CMD ["python", "mcp_server.py"]
