# Tek servis: backend + gömülü MCP. Depo kökünden derlenir:  docker build -t kampus .
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 MCP_GOMULU=1
WORKDIR /srv

COPY backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY backend/data ./data
COPY mcp_server/kampus_mcp ./mcp_server/kampus_mcp

EXPOSE 8000
# TEK süreç: --workers kullanma. Bildirim zamanlayıcısı ve MCP hız sınırı bellekte çalışır.
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
