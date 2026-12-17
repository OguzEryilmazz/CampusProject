"""Mail/takvim taslak uçları ve Db yöntemleri. Gerçek servislere bağlanmaz."""
import asyncio
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import taslaklar
from app.auth import get_current_user
from app.db import Db
from app.taslaklar import TZ, BaglantiYok, GondermeHatasi, router_olustur

UID, BASKA = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
MAIL = {"alici": ["Hoca@Ankara.edu.tr"], "konu": "Randevu talebi", "govde": "Merhaba hocam, yarın görüşebilir miyiz?"}


class SahteDb:
    def __init__(self):
        self.satirlar, self.sayac = {}, 0

    async def taslak_ekle(self, user_id, tur, icerik, gecerlilik):
        self.sayac += 1
        satir = {"id": self.sayac, "user_id": user_id, "tur": tur, "icerik": icerik, "durum": "taslak",
                 "olusturuldu": datetime.now(TZ).isoformat(), "gecerlilik": gecerlilik, "gonderildi": None}
        self.satirlar[self.sayac] = satir
        return dict(satir)

    async def taslak_sayisi(self, user_id, since):
        return sum(1 for s in self.satirlar.values() if s["user_id"] == user_id)

    async def taslaklar_of(self, user_id, durum=None, limit=20):
        return [dict(s) for s in self.satirlar.values() if s["user_id"] == user_id and (not durum or s["durum"] == durum)][:limit]

    async def taslak_bul(self, user_id, taslak_id):
        s = self.satirlar.get(taslak_id)
        return dict(s) if s and s["user_id"] == user_id else None

    async def taslak_durum_guncelle(self, user_id, taslak_id, yeni, onceki, gonderildi=None):
        s = self.satirlar.get(taslak_id)
        if not s or s["user_id"] != user_id or s["durum"] != onceki:
            return None
        s["durum"] = yeni
        if gonderildi:
            s["gonderildi"] = gonderildi
        return dict(s)


class SahteGonderici:
    def __init__(self, hata=False):
        self.cagrilar, self.hata = [], hata

    async def gonder(self, user_id, tur, icerik):
        self.cagrilar.append((user_id, tur, icerik))
        if self.hata:
            raise (self.hata if isinstance(self.hata, Exception) else GondermeHatasi())


@pytest.fixture
def kur():
    def _kur(gonderici=None, kullanici=UID):
        db = SahteDb()
        app = FastAPI()
        app.include_router(router_olustur(lambda: db, get_current_user, lambda: gonderici))
        app.dependency_overrides[get_current_user] = lambda: {"id": kullanici, "email": None}
        return TestClient(app), db, app
    return _kur


def yarin(saat=14, sure=1):
    b = (datetime.now(TZ) + timedelta(days=1)).replace(hour=saat, minute=0, second=0, microsecond=0)
    return b.isoformat(), (b + timedelta(hours=sure)).isoformat()


def test_mail_taslagi_kaydedilir_adres_temizlenir_ve_gonderilmez(kur):
    c, db, _ = kur(SahteGonderici())
    r = c.post("/me/taslaklar/mail", json={**MAIL, "alici": [" Hoca@Ankara.edu.tr ", "hoca@ankara.edu.tr", "b@eng.ankara.edu.tr"]})
    assert r.status_code == 201
    j = r.json()
    assert j["durum"] == "taslak" and j["tur"] == "mail" and j["icerik"]["alici"] == ["hoca@ankara.edu.tr", "b@eng.ankara.edu.tr"]
    assert db.satirlar[j["id"]]["user_id"] == UID


@pytest.mark.parametrize("deger", [
    {"alici": []}, {"alici": ["bozuk"]}, {"alici": ["a@b"]}, {"alici": ["a@b.com, c@d.com"]},
    {"alici": [f"u{i}@ankara.edu.tr" for i in range(6)]}, {"konu": ""}, {"konu": "Selam\nBcc: kotu@x.com"},
    {"govde": "   "}, {"govde": "x" * 5001}])
def test_gecersiz_mail_reddedilir(kur, deger):
    c, db, _ = kur()
    assert c.post("/me/taslaklar/mail", json={**MAIL, **deger}).status_code == 422
    assert db.satirlar == {}


def test_takvim_taslagi_saat_dilimi_ve_dogrulama(kur):
    c, db, _ = kur()
    b, e = yarin()
    naif = b[:16]  # saat dilimsiz → Türkiye saati
    r = c.post("/me/taslaklar/takvim", json={"baslik": "Proje görüşmesi", "baslangic": naif, "bitis": e[:16], "yer": "B-204"})
    assert r.status_code == 201 and r.json()["icerik"]["baslangic"].endswith("+03:00")
    assert c.post("/me/taslaklar/takvim", json={"baslik": "x", "baslangic": e, "bitis": b}).status_code == 422       # bitiş önce
    gecmis = (datetime.now(TZ) - timedelta(days=1)).isoformat()
    assert c.post("/me/taslaklar/takvim", json={"baslik": "x", "baslangic": gecmis, "bitis": b}).status_code == 422   # geçmiş
    uzun = (datetime.fromisoformat(b) + timedelta(hours=25)).isoformat()
    assert c.post("/me/taslaklar/takvim", json={"baslik": "x", "baslangic": b, "bitis": uzun}).status_code == 422     # 24 saati aşar
    assert len(db.satirlar) == 1


def test_gunluk_sinir(kur, monkeypatch):
    monkeypatch.setattr(taslaklar, "GUNLUK_TASLAK_SINIRI", 2)
    c, _, _ = kur()
    assert [c.post("/me/taslaklar/mail", json=MAIL).status_code for _ in range(3)] == [201, 201, 429]


def test_liste_yalniz_kendi_taslaklari_ve_durum_filtresi(kur):
    c, db, app = kur()
    c.post("/me/taslaklar/mail", json=MAIL)
    app.dependency_overrides[get_current_user] = lambda: {"id": BASKA, "email": None}
    c.post("/me/taslaklar/mail", json=MAIL)
    assert [t["id"] for t in c.get("/me/taslaklar").json()] == [2]
    assert c.get("/me/taslaklar", params={"durum": "iptal"}).json() == []
    assert c.get("/me/taslaklar", params={"durum": "gecersiz"}).status_code == 422


def test_onay_saglayici_yoksa_503_ve_taslak_degismez(kur):
    c, db, _ = kur(gonderici=None)
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 503
    assert db.satirlar[tid]["durum"] == "taslak"


def test_onay_gonderir_ve_ikinci_onay_reddedilir(kur):
    g = SahteGonderici()
    c, db, _ = kur(g)
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    r = c.post(f"/me/taslaklar/{tid}/onayla")
    assert r.status_code == 200 and r.json()["durum"] == "gonderildi" and r.json()["gonderildi"]
    assert g.cagrilar == [(UID, "mail", db.satirlar[tid]["icerik"])]
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 409 and len(g.cagrilar) == 1


def test_baskasinin_taslagi_onaylanamaz_ve_iptal_edilemez(kur):
    g = SahteGonderici()
    c, db, app = kur(g)
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    app.dependency_overrides[get_current_user] = lambda: {"id": BASKA, "email": None}
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 404
    assert c.delete(f"/me/taslaklar/{tid}").status_code == 404
    assert g.cagrilar == [] and db.satirlar[tid]["durum"] == "taslak"


def test_suresi_dolan_taslak_gonderilmez(kur):
    g = SahteGonderici()
    c, db, _ = kur(g)
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    db.satirlar[tid]["gecerlilik"] = (datetime.now(TZ) - timedelta(minutes=1)).isoformat()
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 410 and g.cagrilar == []


def test_gonderici_hatasi_502_ve_durum_hata(kur):
    c, db, _ = kur(SahteGonderici(hata=True))
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 502 and db.satirlar[tid]["durum"] == "hata"


def test_iptal_edilen_taslak_onaylanamaz(kur):
    g = SahteGonderici()
    c, db, _ = kur(g)
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    assert c.delete(f"/me/taslaklar/{tid}").status_code == 204
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 409 and g.cagrilar == []
    assert c.delete(f"/me/taslaklar/{tid}").status_code == 409


def test_girissiz_istek_401():
    db = SahteDb()
    app = FastAPI()
    app.include_router(router_olustur(lambda: db, get_current_user, lambda: None))
    c = TestClient(app)
    assert c.post("/me/taslaklar/mail", json=MAIL).status_code == 401 and c.get("/me/taslaklar").status_code == 401


def test_db_sorgulari_kullaniciya_ve_duruma_baglanir():
    istekler = []

    def handler(request: httpx.Request):
        istekler.append(request)
        return httpx.Response(200, json=[{"id": 1}])

    db = Db("http://sb.test", "anahtar", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(db.taslak_durum_guncelle(UID, 7, "onaylandi", onceki="taslak"))
    p = dict(istekler[-1].url.params)
    assert istekler[-1].method == "PATCH" and p == {"id": "eq.7", "user_id": f"eq.{UID}", "durum": "eq.taslak"}
    asyncio.run(db.taslak_bul(UID, 7))
    assert dict(istekler[-1].url.params)["user_id"] == f"eq.{UID}"
    asyncio.run(db.taslaklar_of(UID, "taslak", 5))
    q = dict(istekler[-1].url.params)
    assert q["durum"] == "eq.taslak" and q["limit"] == "5" and q["user_id"] == f"eq.{UID}"


def test_db_bos_guncelleme_none_doner():
    db = Db("http://sb.test", "k", http=httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=[]))))
    assert asyncio.run(db.taslak_durum_guncelle(UID, 1, "iptal", onceki="taslak")) is None


def test_dis_adrese_varsayilan_olarak_taslak_hazirlanir(kur):
    c, _, _ = kur()
    assert c.post("/me/taslaklar/mail", json={**MAIL, "alici": ["a@gmail.com"]}).status_code == 201


@pytest.mark.parametrize("adres,kod", [("a@ankara.edu.tr", 201), ("a@eng.ankara.edu.tr", 201), ("a@gmail.com", 422),
                                       ("a@ankara.edu.tr.evil.com", 422), ("a@evilankara.edu.tr", 422)])
def test_sadece_kurum_ayari_acikken_alan_kisiti(kur, monkeypatch, adres, kod):
    monkeypatch.setenv("TASLAK_SADECE_KURUM", "1")
    c, _, _ = kur()
    assert c.post("/me/taslaklar/mail", json={**MAIL, "alici": [adres]}).status_code == kod


def test_beklenmeyen_gonderici_hatasi_502_ve_durum_hata(kur):
    c, db, _ = kur(SahteGonderici(hata=RuntimeError("beklenmedik")))
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    r = c.post(f"/me/taslaklar/{tid}/onayla")
    assert r.status_code == 502 and db.satirlar[tid]["durum"] == "hata" and "beklenmedik" not in r.text


def test_google_bagli_degilse_412_ve_taslak_korunur(kur):
    g = SahteGonderici(hata=BaglantiYok())
    c, db, _ = kur(g)
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 412
    assert db.satirlar[tid]["durum"] == "taslak"          # bağlayınca yeniden onaylanabilir
    g.hata = False
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 200
