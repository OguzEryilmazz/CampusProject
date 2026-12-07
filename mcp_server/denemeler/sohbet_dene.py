"""Gemini + MCP deneme sohbeti (terminalde).

Kullanım (mcp_server klasöründen):
    $env:GEMINI_API_KEY = "<anahtarın>"          # yalnızca bu terminal oturumunda
    python -m denemeler.sohbet_dene                # etkileşimli
    python -m denemeler.sohbet_dene --tek "Bugün dersim var mı?"

Token: KAMPUS_TOKEN ortam değişkeni ya da çalışınca gizli giriş sorulur (ekranda görünmez).
Önkoşul: backend (8000) ve MCP sunucusu (8080) çalışıyor olmalı.
"""
import argparse
import asyncio
import getpass
import os
import sys

from google.genai import errors

from .cekirdek import cevapla, deklarasyonlar
from .gemini_model import GeminiModel
from .mcp_istemci import McpAracIstemcisi


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tek", help="tek soru sor ve çık")
    ap.add_argument("--url", default=os.environ.get("MCP_URL", "http://127.0.0.1:8080/mcp"))
    a = ap.parse_args()

    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit("GEMINI_API_KEY tanımlı değil. Önce: $env:GEMINI_API_KEY = \"<anahtarın>\"")
    token = os.environ.get("KAMPUS_TOKEN") or getpass.getpass("Kampüs token'ı (görünmez): ").strip()
    if token.lower().startswith("bearer "):
        token = token[7:]

    model = GeminiModel()
    print(f"Model: {model.model}")
    gecmis = []
    async with McpAracIstemcisi(a.url, token) as mcp:
        araclar = deklarasyonlar(await mcp.araclar())
        print(f"MCP'den {len(araclar[0].function_declarations)} araç alındı.\n")

        gecmis_onceki = 0

        async def sor(soru):
            nonlocal gecmis_onceki
            gecmis_onceki = len(gecmis)
            try:
                yanit = await cevapla(soru, gecmis, model, mcp, araclar,
                                      olay=lambda ad, args: print(f"  [araç] {ad} {args}"),
                                      sunucu_talimati=mcp.talimat)
            except errors.APIError as e:
                # Gemini hatası: kısa özet göster, sohbeti çökertme. Başarısız tur geçmişten çıkarılır.
                del gecmis[gecmis_onceki:]
                print(f"\nGemini hatası ({getattr(e, 'code', '?')} {e.status}): {e.message}\n")
                return
            print(f"\nAsistan: {yanit}\n")

        if a.tek:
            await sor(a.tek)
            return
        print("Soru yaz, boş satırla çık.")
        while True:
            soru = input("Sen: ").strip()
            if not soru:
                break
            await sor(soru)


if __name__ == "__main__":
    asyncio.run(main())
