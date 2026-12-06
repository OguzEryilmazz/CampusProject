"""MCP'nin backend sürecine gömülmesi (MCP_GOMULU=1): bağlama noktası, kimlik zorunluluğu, kapalıyken etkisizlik."""
from contextlib import asynccontextmanager

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import chat, mcp_gomulu

INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
BASLIK = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def test_kapaliyken_yukleme_yok(monkeypatch):
    monkeypatch.delenv("MCP_GOMULU", raising=False)
    assert mcp_gomulu.yukle() is None and not mcp_gomulu.aktif()


def test_adres_ve_sohbet_varsayilani(monkeypatch):
    monkeypatch.setenv("PORT", "9000")
    monkeypatch.delenv("MCP_URL", raising=False)
    monkeypatch.setenv("MCP_GOMULU", "1")
    assert mcp_gomulu.adres() == "http://127.0.0.1:9000/mcp-server/mcp"
    assert chat.mcp_url() == mcp_gomulu.adres()          # gömülüyken sohbet kendi içindeki MCP'ye gider
    monkeypatch.setenv("MCP_URL", "https://baska/mcp")
    assert chat.mcp_url() == "https://baska/mcp"         # açıkça verilen adres önceliklidir
    monkeypatch.delenv("MCP_URL")
    monkeypatch.setenv("MCP_GOMULU", "0")
    assert chat.mcp_url() == "http://127.0.0.1:8080/mcp"  # kapalıyken eski varsayılan


def test_gomulu_mcp_baglanir_ve_kimlik_ister(monkeypatch):
    monkeypatch.setenv("MCP_GOMULU", "1")
    monkeypatch.setenv("PORT", "8000")
    mcp_app = mcp_gomulu.yukle()
    assert mcp_app is not None

    @asynccontextmanager
    async def lifespan(app):
        async with mcp_app.lifespan(app):
            yield

    app = FastAPI(lifespan=lifespan)
    app.mount(mcp_gomulu.MOUNT, mcp_app)
    with TestClient(app) as c:
        r = c.post(mcp_gomulu.MOUNT + "/mcp", json=INIT, headers=BASLIK)
        assert r.status_code == 401 and r.json()["hata_kodu"] == "KIMLIK_GEREKLI"
