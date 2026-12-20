# Hosted MCP server for the knowledge base (Cloud Run).  See docs/deploy-cloud-run.md.
FROM mirror.gcr.io/library/python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MCP_TRANSPORT=streamable-http \
    KB_DATA_URL=https://raw.githubusercontent.com/Amitro123/knowledgeBase-Agent/main/data \
    KB_REFRESH_SECONDS=900 \
    KB_QUERY_LOG=1 \
    KB_EMBED_CACHE=/app/.kb-fastembed

WORKDIR /app
COPY scripts/requirements-mcp.txt scripts/requirements-embeddings.txt scripts/
RUN pip install --no-cache-dir -r scripts/requirements-mcp.txt -r scripts/requirements-embeddings.txt

COPY scripts/ scripts/
COPY data/ data/

# The embedding model for cascade search, baked in (about 220 MB) so the
# server never downloads at runtime.  If this step can't reach Hugging Face,
# the build fails rather than ship a server that silently runs graph-only.
RUN python scripts/mcp_server.py --download-embed-model \
 && python -c "import sys; sys.path.insert(0, 'scripts'); import mcp_server as m; sys.exit(m._search_mode() != 'cascade')"

# Data snapshot baked in for an instant start; the refresher keeps it current.
RUN useradd --create-home --uid 10001 kb && chown -R kb /app/data
USER kb

EXPOSE 8080
CMD ["python", "scripts/mcp_server.py"]
