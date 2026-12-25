"""Ders programını takvime ekleme taslağı: uç ve Google tarafı."""
import asyncio
import json
from datetime import date, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import google
from app.auth import get_current_user
from app.google import GoogleServisi
from app.taslaklar import MAX_DERS, TZ, router_olustur
from tests.test_google import AYAR, UID, BaglantiDb, Sahte, baglan
from tests.test_taslaklar import SahteDb
from datetime import datetime

BUGUN = datetime.now(TZ).date()
DERSLER = [{"id": 1, "gun": 1, "baslangic": "09:00:00", "bitis": "10:50:00", "baslik": "Algoritma", "yer": "B-204"},
           {"id": 2, "gun": 3, "baslangic": "13:00:00", "bitis": "14:50:00", "baslik": "Veri Yapıları", "yer": None}]


class ProgramDb(SahteDb):
    def __init__(self, dersler=None):
        super().__init__()
        self.dersler = DERSLER if dersler is None else dersler

    async def schedule_of(self, user_id, gun=None):
        return [d for d in self.dersler if gun is None or d["gun"] == gun]


def kur(dersler=None):
    db = ProgramDb(dersler)
    app = FastAPI()
    app.include_router(router_olustur(lambda: db, get_current_user, lambda: None))
    app.dependency_overrides[get_current_user] = lambda: {"id": UID, "email": None}
    return TestClient(app), db


def donem(gun=60):
    return (BUGUN + timedelta(days=gun)).isoformat()


def test_taslak_sunucudaki_programdan_olusur_ve_istemci_ders_gonderemez():
    c, db = kur()
    r = c.post("/me/taslaklar/ders-programi",
               json={"bitis_tarihi": donem(), "hatirlatma_dk": 60,
                     "dersler": [{"gun": 5, "baslangic": "01:00", "bitis": "02:00", "baslik": "UYDURMA"}]})
    assert r.status_code == 201 and r.json()["tur"] == "ders_programi" and r.json()["durum"] == "taslak"
    ic = r.json()["icerik"]
    assert [d["baslik"] for d in ic["dersler"]] == ["Algoritma", "Veri Yapıları"] and "UYDURMA" not in json.dumps(ic)
    assert ic["dersler"][0] == {"gun": 1, "baslangic": "09:00", "bitis": "10:50", "baslik": "Algoritma", "yer": "B-204"}
    assert ic["hatirlatma_dk"] == 60 and ic["baslangic_tarihi"] == BUGUN.isoformat()


@pytest.mark.parametrize("govde", [
    {"bitis_tarihi": (BUGUN - timedelta(days=1)).isoformat()},        # geçmiş
    {"bitis_tarihi": donem(400)},                                    # çok uzun dönem
    {"bitis_tarihi": donem(), "hatirlatma_dk": -1}, {"bitis_tarihi": donem(), "hatirlatma_dk": 5000},
    {"bitis_tarihi": "yarin"}, {}])
def test_gecersiz_donem_ve_hatirlatma_reddedilir(govde):
    c, _ = kur()
    assert c.post("/me/taslaklar/ders-programi", json=govde).status_code == 422


def test_bos_ya_da_cok_buyuk_program_reddedilir():
    c, _ = kur(dersler=[])
    assert c.post("/me/taslaklar/ders-programi", json={"bitis_tarihi": donem()}).status_code == 422
    c, _ = kur(dersler=[{**DERSLER[0], "id": i} for i in range(MAX_DERS + 1)])
    assert c.post("/me/taslaklar/ders-programi", json={"bitis_tarihi": donem()}).status_code == 422


# ---------------------------------------------------------------- Google tarafı
def icerik(bas="2026-12-23", bit="2027-01-22", dk=60):          # 23.12.2026 Çarşamba
    return {"baslangic_tarihi": bas, "bitis_tarihi": bit, "hatirlatma_dk": dk,
            "dersler": [{"gun": 1, "baslangic": "09:00", "bitis": "10:50", "baslik": "Algoritma", "yer": "B-204"},
                        {"gun": 3, "baslangic": "13:00", "bitis": "14:50", "baslik": "Veri Yapıları", "yer": None}]}


class TakvimSahte(Sahte):
    def __init__(self, var=()):
        super().__init__()
        self.var = set(var)

    def __call__(self, req):
        if str(req.url).startswith(google.TAKVIM_EKLE) and req.method == "GET":
            self.istekler.append(req)
            anahtar = req.url.params["privateExtendedProperty"].split("=", 1)[1]
            return httpx.Response(200, json={"items": [{"id": "x"}] if anahtar in self.var else []})
        return super().__call__(req)


def servis(sahte):
    db = BaglantiDb()
    s = GoogleServisi(db, AYAR, httpx.AsyncClient(transport=httpx.MockTransport(sahte)))
    baglan(s, db)
    return s


def olaylar(sahte):
    return [json.loads(i.content) for i in sahte.istekler if i.method == "POST" and str(i.url) == google.TAKVIM_EKLE]


def test_her_ders_icin_ilk_haftadan_baslayan_haftalik_etkinlik_ve_hatirlatma():
    sahte = TakvimSahte()
    asyncio.run(servis(sahte).gonder(UID, "ders_programi", icerik()))
    pzt, car = olaylar(sahte)
    assert pzt["start"]["dateTime"] == "2026-12-28T09:00:00" and pzt["end"]["dateTime"] == "2026-12-28T10:50:00"   # ilk Pazartesi
    assert car["start"]["dateTime"] == "2026-12-23T13:00:00"                                                       # bugünün kendisi (Çarşamba)
    assert pzt["recurrence"] == ["RRULE:FREQ=WEEKLY;UNTIL=20270122T205959Z"] and pzt["start"]["timeZone"] == "Europe/Istanbul"
    assert pzt["location"] == "B-204" and "location" not in car
    assert pzt["reminders"] == {"useDefault": False, "overrides": [{"method": "popup", "minutes": 60}]}
    assert pzt["extendedProperties"]["private"]["kampus_ders"] != car["extendedProperties"]["private"]["kampus_ders"]


def test_hatirlatma_belirtilmediyse_takvimin_varsayilani_kullanilir():
    sahte = TakvimSahte()
    asyncio.run(servis(sahte).gonder(UID, "ders_programi", icerik(dk=None)))
    assert all("reminders" not in o for o in olaylar(sahte))


def test_daha_once_eklenen_ders_tekrar_eklenmez():
    ilk = TakvimSahte()
    asyncio.run(servis(ilk).gonder(UID, "ders_programi", icerik()))
    anahtarlar = {o["extendedProperties"]["private"]["kampus_ders"] for o in olaylar(ilk)}
    ikinci = TakvimSahte(var=anahtarlar)
    asyncio.run(servis(ikinci).gonder(UID, "ders_programi", icerik()))
    assert olaylar(ikinci) == []                                   # hepsi zaten var


def test_donem_bitisinden_sonraya_dusen_ilk_ders_atlanir():
    sahte = TakvimSahte()
    asyncio.run(servis(sahte).gonder(UID, "ders_programi", icerik(bas="2026-12-23", bit="2026-12-25")))   # Pzt'ye ulaşılmaz
    assert [o["summary"] for o in olaylar(sahte)] == ["Veri Yapıları"]


def test_google_hatasi_gondermehatasi_ve_baglanti_yok():
    from app.taslaklar import BaglantiYok, GondermeHatasi

    class Hata(TakvimSahte):
        def __call__(self, req):
            if req.method == "POST" and str(req.url) == google.TAKVIM_EKLE:
                return httpx.Response(self.kod, json={})
            return super().__call__(req)

    h = Hata(); h.kod = 500
    with pytest.raises(GondermeHatasi):
        asyncio.run(servis(h).gonder(UID, "ders_programi", icerik()))
    h = Hata(); h.kod = 401
    with pytest.raises(BaglantiYok):
        asyncio.run(servis(h).gonder(UID, "ders_programi", icerik()))
