import asyncio
import json

import httpx

from kampus_mcp import taslak_araclari as t

TASLAK = {"id": 7, "tur": "mail", "durum": "taslak", "icerik": {"alici": ["a@b.com"], "konu": "K", "govde": "G"},
          "olusturuldu": "2026-12-07T10:00:00+03:00", "gecerlilik": "2026-12-08T10:00:00+03:00", "gonderildi": None}


def calistir(c):
    return asyncio.run(c)


def test_mail_taslagi_gonderilmedigini_acikca_soyler(sahte_backend):
    istekler = sahte_backend(lambda r: httpx.Response(201, json=TASLAK))
    c = calistir(t.mail_taslagi_hazirla(["a@b.com"], "K", "G"))
    assert c["taslak_id"] == 7 and c["durum"] == "taslak" and "MAIL GÖNDERİLMEDİ" in c["sonraki_adim"]
    assert istekler[0].method == "POST" and istekler[0].url.path == "/me/taslaklar/mail"
    assert json.loads(istekler[0].content) == {"alici": ["a@b.com"], "konu": "K", "govde": "G"}
    assert istekler[0].headers["authorization"] == "Bearer iyi-token-1234567890"


def test_takvim_taslagi_bos_alanlari_gondermez(sahte_backend):
    istekler = sahte_backend(lambda r: httpx.Response(201, json={**TASLAK, "tur": "takvim"}))
    c = calistir(t.takvim_taslagi_hazirla("Görüşme", "2026-12-08T14:00", "2026-12-08T15:00"))
    assert "TAKVİME EKLENMEDİ" in c["sonraki_adim"]
    assert json.loads(istekler[0].content) == {"baslik": "Görüşme", "baslangic": "2026-12-08T14:00", "bitis": "2026-12-08T15:00"}
    calistir(t.takvim_taslagi_hazirla("G", "2026-12-08T14:00", "2026-12-08T15:00", yer="B-204", aciklama="x"))
    assert json.loads(istekler[1].content)["yer"] == "B-204"


def test_dogrulama_hatasi_alan_ve_nedeni_iletir_degeri_sizdirmaz(sahte_backend):
    detay = {"detail": [{"loc": ["body", "alici"], "msg": "Value error, Geçersiz e-posta adresi: bozuk",
                         "type": "value_error", "input": ["bozuk-gizli-deger"]},
                        {"loc": ["body", "konu"], "msg": "String should have at least 1 character", "input": ""}]}
    sahte_backend(lambda r: httpx.Response(422, json=detay))
    c = calistir(t.mail_taslagi_hazirla(["bozuk"], "", "G"))
    assert c["hata_kodu"] == "PARAMETRE_GECERSIZ"
    assert "alici: Geçersiz e-posta adresi" in c["mesaj"] and "konu:" in c["mesaj"]
    assert "gizli-deger" not in c["mesaj"] and "Value error" not in c["mesaj"]


def test_bozuk_422_govdesi_genel_mesaja_duser(sahte_backend):
    sahte_backend(lambda r: httpx.Response(422, text="yaml degil"))
    assert calistir(t.mail_taslagi_hazirla(["a@b.com"], "K", "G"))["mesaj"] == "Gönderilen değerler geçersiz."


def test_gunluk_sinir_ve_hatalar(sahte_backend):
    for durum, kod in {429: "ORAN_SINIRI", 401: "TOKEN_GECERSIZ", 503: "GECICI_HATA"}.items():
        sahte_backend(lambda r, d=durum: httpx.Response(d, json={"detail": "ic"}))
        assert calistir(t.mail_taslagi_hazirla(["a@b.com"], "K", "G"))["hata_kodu"] == kod


def test_kimlik_yoksa_backende_gidilmez(sahte_backend, monkeypatch):
    from kampus_mcp import backend_client
    from kampus_mcp.backend_client import HataKodu

    def yok():
        raise HataKodu("KIMLIK_GEREKLI", "Oturum bilgisi bulunamadı.")

    monkeypatch.setattr(backend_client, "_auth_basligi", yok)
    istekler = sahte_backend(lambda r: httpx.Response(201, json=TASLAK))
    assert calistir(t.mail_taslagi_hazirla(["a@b.com"], "K", "G"))["hata_kodu"] == "KIMLIK_GEREKLI" and istekler == []


def test_taslaklarim_getir_filtre_ve_limit(sahte_backend):
    istekler = sahte_backend(lambda r: httpx.Response(200, json=[TASLAK]))
    c = calistir(t.taslaklarim_getir("taslak", 99))
    assert dict(istekler[0].url.params) == {"limit": "20", "durum": "taslak"}
    assert c["toplam"] == 1 and c["taslaklar"][0]["taslak_id"] == 7 and c["taslaklar"][0]["gonderildi"] is None
    calistir(t.taslaklarim_getir())
    assert dict(istekler[1].url.params) == {"limit": "5"}


def test_ders_programi_taslagi_ders_listesi_gondermez_ve_eklenmedigini_soyler(sahte_backend):
    ic = {"dersler": [{"baslik": "A"}, {"baslik": "B"}]}
    istekler = sahte_backend(lambda r: httpx.Response(201, json={**TASLAK, "tur": "ders_programi", "icerik": ic}))
    c = calistir(t.ders_programi_taslagi_hazirla("2027-01-22", 60))
    assert c["ders_sayisi"] == 2 and "EKLENMEDİ" in c["sonraki_adim"] and c["tur"] == "ders_programi"
    assert istekler[0].url.path == "/me/taslaklar/ders-programi"
    assert json.loads(istekler[0].content) == {"bitis_tarihi": "2027-01-22", "hatirlatma_dk": 60}
    calistir(t.ders_programi_taslagi_hazirla("2027-01-22"))
    assert json.loads(istekler[1].content) == {"bitis_tarihi": "2027-01-22"}
