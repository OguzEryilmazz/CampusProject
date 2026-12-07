"""MCP sunucusunu backend sürecinin içine gömer: tek servis, tek port.

Açmak için ortamda MCP_GOMULU=1. MCP uç noktası `/mcp-server/mcp` olur; MCP, backend'e kendi üzerinden
(127.0.0.1:PORT) bağlanır. `kampus_mcp` paketi içe aktarılabilir olmalı: Docker imajında /srv/kampus_mcp,
yerelde ../mcp_server klasörü otomatik eklenir. Kapalıyken hiçbir şey değişmez.
"""
import os
import sys
from pathlib import Path

MOUNT = "/mcp-server"


def aktif() -> bool:
    return os.environ.get("MCP_GOMULU", "").strip() == "1"


def adres() -> str:
    """Backend'in kendi içindeki MCP'ye bağlanmak için kullandığı adres."""
    return f"http://127.0.0.1:{os.environ.get('PORT', '8000')}{MOUNT}/mcp"


def yukle():
    """Gömülü MCP ASGI uygulamasını döndürür; kapalıysa None."""
    if not aktif():
        return None
    # depoda: <kök>/mcp_server (backend/app'in iki üstü); Docker'da: /srv/mcp_server (app'in bir üstü)
    for ust in (Path(__file__).resolve().parents[2], Path(__file__).resolve().parents[1]):
        yerel = ust / "mcp_server"
        if yerel.is_dir():
            if str(yerel) not in sys.path:
                sys.path.append(str(yerel))
            break
    os.environ.setdefault("BACKEND_URL", f"http://127.0.0.1:{os.environ.get('PORT', '8000')}")
    from kampus_mcp.server import uygulama   # BACKEND_URL içe aktarma sırasında okunur
    return uygulama()
