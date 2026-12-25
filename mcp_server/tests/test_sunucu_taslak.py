import asyncio

from fastmcp import Client

from kampus_mcp.server import SURUM, TALIMAT, mcp

BEKLENEN = {
    "profilim_getir", "favori_duraklarim_getir", "ders_programim_getir", "siradaki_dersim_getir",
    "okula_gelis_ozeti", "durak_yaklasan_araclar", "bildirimlerim_getir", "dokuman_ara",
    "mail_taslagi_hazirla", "takvim_taslagi_hazirla", "taslaklarim_getir", "ders_programi_taslagi_hazirla",
}


def _araclar():
    async def al():
        async with Client(mcp) as c:
            return {t.name: t for t in await c.list_tools()}
    return asyncio.run(al())


def test_arac_listesi_beklenen_ve_gonderme_araci_yok():
    # Gönderme/onaylama aracı eklemek bilinçli bir karar olmalı: bu test o zaman bilerek değiştirilir.
    adlar = set(_araclar())
    assert adlar == BEKLENEN
    assert not any(a for a in adlar if a.endswith("_gonder") or "onayla" in a)


def test_talimat_her_araci_adiyla_anar():
    for ad in _araclar():
        assert ad in TALIMAT, f"{ad} sunucu talimatında yok"


def test_taslak_araclari_gonderilmedigini_aciklamada_belirtir():
    a = _araclar()
    assert "GÖNDERMEZ" in a["mail_taslagi_hazirla"].description
    assert "EKLEMEZ" in a["takvim_taslagi_hazirla"].description
    assert "EKLEMEZ" in a["ders_programi_taslagi_hazirla"].description
    assert "YALNIZCA TASLAK" in TALIMAT and "gönderdim" in TALIMAT


def _sema(arac):
    return getattr(arac, "input_schema", None) or arac.inputSchema  # yeni / eski fastmcp


def test_taslak_arac_semalari_sinirlari_tasir():
    a = _araclar()
    alici = _sema(a["mail_taslagi_hazirla"])["properties"]["alici"]
    assert alici["maxItems"] == 5 and alici["minItems"] == 1
    assert set(_sema(a["mail_taslagi_hazirla"])["required"]) == {"alici", "konu", "govde"}
    assert set(_sema(a["takvim_taslagi_hazirla"])["required"]) == {"baslik", "baslangic", "bitis"}
    assert _sema(a["ders_programi_taslagi_hazirla"])["required"] == ["bitis_tarihi"]   # ders listesi parametresi yok


def test_surum_bildirilir():
    async def al():
        async with Client(mcp) as c:
            return c.server_info.version
    assert asyncio.run(al()) == SURUM
