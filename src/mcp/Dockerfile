# AROS MCP server (Streamable HTTP on :8765/mcp)
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt
COPY aros_mcp.py .
RUN useradd --create-home --uid 10001 aros
USER aros

EXPOSE 8765
HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8765/healthz', timeout=4).status == 200 else 1)"
CMD ["python", "aros_mcp.py", "--transport", "http", "--host", "0.0.0.0", "--port", "8765"]
