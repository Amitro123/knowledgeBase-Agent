# Hosted MCP server for the knowledge base (Cloud Run).  See docs/deploy-cloud-run.md.
FROM mirror.gcr.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MCP_TRANSPORT=streamable-http \
    KB_DATA_URL=https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/data \
    KB_REFRESH_SECONDS=900 \
    KB_QUERY_LOG=1

WORKDIR /app
COPY scripts/requirements-mcp.txt scripts/
RUN pip install --no-cache-dir -r scripts/requirements-mcp.txt

COPY scripts/ scripts/
COPY data/ data/

# Data snapshot baked in for an instant start; the refresher keeps it current.
RUN useradd --create-home --uid 10001 kb && chown -R kb /app/data
USER kb

EXPOSE 8080
CMD ["python", "scripts/mcp_server.py"]
