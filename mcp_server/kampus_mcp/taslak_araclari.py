"""Mail ve takvim TASLAK araçları.

Bu araçlar hiçbir şey göndermez ve takvime eklemez: backend'e bir taslak kaydeder. Gönderme, kullanıcının
uygulamadaki onay kartından (POST /me/taslaklar/{id}/onayla) olur; MCP'de bunun karşılığı yoktur.
"""
from .backend_client import HataKodu, backend_get, backend_post

MAIL_SONRAKI_ADIM = ("Taslak kaydedildi ama MAIL GÖNDERİLMEDİ. Kullanıcıya taslağı kısaca özetle (kime, konu) ve "
                     "uygulamadaki onay kartından Gönder'e basması gerektiğini söyle. Gönderdiğini söyleme.")
TAKVIM_SONRAKI_ADIM = ("Taslak kaydedildi ama TAKVİME EKLENMEDİ. Kullanıcıya etkinliği kısaca özetle (başlık, gün, saat) "
                       "ve uygulamadaki onay kartından Ekle'ye basması gerektiğini söyle. Eklediğini söyleme.")


def _taslak(t: dict) -> dict:
    return {"taslak_id": t["id"], "tur": t["tur"], "durum": t["durum"], "icerik": t["icerik"],
            "gecerlilik": t["gecerlilik"]}


async def _guvenli(is_):
    try:
        return await is_()
    except HataKodu as e:
        return e.govde()


async def mail_taslagi_hazirla(alici: list[str], konu: str, govde: str) -> dict:
    async def is_():
        t = await backend_post("/me/taslaklar/mail", {"alici": alici, "konu": konu, "govde": govde})
        return {**_taslak(t), "sonraki_adim": MAIL_SONRAKI_ADIM}
    return await _guvenli(is_)


async def takvim_taslagi_hazirla(baslik: str, baslangic: str, bitis: str, yer: str | None = None,
                                 aciklama: str | None = None) -> dict:
    async def is_():
        govde = {"baslik": baslik, "baslangic": baslangic, "bitis": bitis}
        if yer:
            govde["yer"] = yer
        if aciklama:
            govde["aciklama"] = aciklama
        t = await backend_post("/me/taslaklar/takvim", govde)
        return {**_taslak(t), "sonraki_adim": TAKVIM_SONRAKI_ADIM}
    return await _guvenli(is_)


DERS_SONRAKI_ADIM = ("Taslak kaydedildi ama DERSLER TAKVİME EKLENMEDİ. Kullanıcıya kaç ders, hangi dönem aralığı ve hatırlatma "
                     "süresini kısaca özetle ve uygulamadaki onay kartından Ekle'ye basması gerektiğini söyle. Eklediğini söyleme.")


async def ders_programi_taslagi_hazirla(bitis_tarihi: str, hatirlatma_dk: int | None = None,
                                        baslangic_tarihi: str | None = None) -> dict:
    async def is_():
        govde = {"bitis_tarihi": bitis_tarihi}
        if hatirlatma_dk is not None:
            govde["hatirlatma_dk"] = hatirlatma_dk
        if baslangic_tarihi:
            govde["baslangic_tarihi"] = baslangic_tarihi
        t = await backend_post("/me/taslaklar/ders-programi", govde)
        ic = t.get("icerik") or {}
        return {**_taslak(t), "ders_sayisi": len(ic.get("dersler") or []), "sonraki_adim": DERS_SONRAKI_ADIM}
    return await _guvenli(is_)


async def taslaklarim_getir(durum: str | None = None, limit: int = 5) -> dict:
    async def is_():
        params = {"limit": max(1, min(limit, 20))}
        if durum:
            params["durum"] = durum
        liste = await backend_get("/me/taslaklar", params)
        return {"toplam": len(liste), "taslaklar": [_taslak(t) | {"olusturuldu": t.get("olusturuldu"),
                                                                  "gonderildi": t.get("gonderildi")} for t in liste]}
    return await _guvenli(is_)
