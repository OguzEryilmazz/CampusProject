"""Google bağlama ve gönderici testleri. Gerçek Google'a bağlanmaz (httpx.MockTransport)."""
import asyncio
import base64
import json
import logging
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from cryptography.fernet import Fernet
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import google
from app.auth import get_current_user
from app.config import GOOGLE_KAPSAMLAR, google_ayari
from app.google import GoogleServisi, Sifre, router_olustur
from app.taslaklar import BaglantiYok, GondermeHatasi, router_olustur as taslak_router
from tests.test_taslaklar import MAIL, SahteDb, yarin

UID, BASKA = "11111111-1111-1111-1111-111111111111", "22222222-2222-2222-2222-222222222222"
ANAHTAR = Fernet.generate_key().decode()
AYAR = {"GOOGLE_CLIENT_ID": "cid", "GOOGLE_CLIENT_SECRET": "gizli-secret", "GOOGLE_REDIRECT_URI": "https://x.test/google/callback",
        "GOOGLE_TOKEN_KEY": ANAHTAR}
KAPSAM = " ".join(GOOGLE_KAPSAMLAR)


class BaglantiDb(SahteDb):
    def __init__(self):
        super().__init__()
        self.baglanti = {}

    async def google_baglanti_kaydet(self, user_id, sifreli, kapsamlar):
        self.baglanti[user_id] = {"refresh_token_sifreli": sifreli, "kapsamlar": kapsamlar}

    async def google_baglanti_getir(self, user_id):
        return self.baglanti.get(user_id)

    async def google_baglanti_sil(self, user_id):
        self.baglanti.pop(user_id, None)


class Sahte:
    """Google uçlarını taklit eder ve gelen istekleri kaydeder."""
    def __init__(self, token=None, gonder=None):
        self.istekler = []
        self.token = token or (200, {"access_token": "erisim-1", "refresh_token": "yenile-1", "scope": KAPSAM})
        self.gonder = gonder or (200, {"id": "m1"})

    def __call__(self, req: httpx.Request):
        self.istekler.append(req)
        if str(req.url).startswith(google.TOKEN_ADRESI):
            return httpx.Response(self.token[0], json=self.token[1])
        if str(req.url).startswith(google.IPTAL_ADRESI):
            return httpx.Response(200)
        return httpx.Response(self.gonder[0], json=self.gonder[1])


def servis(sahte=None, db=None):
    sahte = sahte or Sahte()
    db = db or BaglantiDb()
    return GoogleServisi(db, AYAR, httpx.AsyncClient(transport=httpx.MockTransport(sahte))), db, sahte


def baglan(s, db, uid=UID):
    db.baglanti[uid] = {"refresh_token_sifreli": s.sifre.sifrele("yenile-1"), "kapsamlar": KAPSAM}


# ---------------------------------------------------------------- şifre ve state
def test_token_sifrelenir_ve_geri_cozulur():
    s = Sifre(ANAHTAR)
    sifreli = s.sifrele("cok-gizli-token")
    assert "cok-gizli-token" not in sifreli and s.coz(sifreli) == "cok-gizli-token"
    with pytest.raises(ValueError):
        Sifre(Fernet.generate_key().decode()).coz(sifreli)           # başka anahtarla çözülmez


def test_kisa_anahtar_reddedilir_uzun_metin_kabul_edilir():
    with pytest.raises(ValueError):
        Sifre("kisa")
    assert Sifre("x" * 40).coz(Sifre("x" * 40).sifrele("a")) == "a"


def test_state_dogru_suresi_dolan_ve_kurcalanan():
    s = Sifre(ANAHTAR)
    st = s.state_uret(UID, simdi=1000)
    assert s.state_coz(st, simdi=1100) == UID
    assert s.state_coz(st, simdi=1000 + google.STATE_OMRU_SN + 1) is None       # süresi doldu
    veri, imza = st.split(".")
    sahte_veri = base64.urlsafe_b64encode(json.dumps({"u": BASKA, "e": 9999999999, "n": "a"}).encode()).decode().rstrip("=")
    assert s.state_coz(f"{sahte_veri}.{imza}") is None                           # başka kullanıcı kimliği yazılamaz
    assert Sifre(Fernet.generate_key().decode()).state_coz(st, simdi=1100) is None
    assert s.state_coz("bozuk") is None and s.state_coz("") is None


def test_ayar_eksikse_none(monkeypatch):
    for a in AYAR:
        monkeypatch.setenv(a, "x")
    assert google_ayari() is not None
    monkeypatch.delenv("GOOGLE_CLIENT_SECRET")
    assert google_ayari() is None


# ---------------------------------------------------------------- bağlama
def test_yetki_adresi_dar_kapsam_ve_gizli_icermez():
    s, _, _ = servis()
    u = urlparse(s.yetki_adresi(UID))
    q = {k: v[0] for k, v in parse_qs(u.query).items()}
    assert u.netloc == "accounts.google.com" and q["access_type"] == "offline" and q["prompt"] == "consent"
    assert set(q["scope"].split()) == set(GOOGLE_KAPSAMLAR) and "readonly" not in q["scope"]
    assert "gizli-secret" not in s.yetki_adresi(UID) and s.sifre.state_coz(q["state"]) == UID


def test_kod_baglanir_token_sifreli_saklanir():
    s, db, sahte = servis()
    assert asyncio.run(s.kodu_bagla(UID, "kod-1"))
    kayit = db.baglanti[UID]
    assert "yenile-1" not in kayit["refresh_token_sifreli"] and s.sifre.coz(kayit["refresh_token_sifreli"]) == "yenile-1"


@pytest.mark.parametrize("token", [
    (200, {"access_token": "a", "refresh_token": "r", "scope": GOOGLE_KAPSAMLAR[0]}),   # takvim izni verilmemiş
    (200, {"access_token": "a", "scope": KAPSAM}),                                       # refresh_token yok
    (400, {"error": "invalid_grant"})])
def test_eksik_izin_ya_da_kod_reddedilir(token):
    s, db, _ = servis(Sahte(token=token))
    assert not asyncio.run(s.kodu_bagla(UID, "kod"))
    assert db.baglanti == {}


def kur_google(s, db, kullanici=UID):
    app = FastAPI()
    app.include_router(router_olustur(lambda: db, get_current_user, lambda: s))
    app.dependency_overrides[get_current_user] = lambda: {"id": kullanici, "email": None}
    return TestClient(app)


def test_callback_state_ile_kullaniciya_baglar():
    s, db, _ = servis()
    c = kur_google(s, db, kullanici=BASKA)           # callback giriş istemez; kullanıcı state'ten gelir
    r = c.get("/google/callback", params={"code": "k", "state": s.sifre.state_uret(UID)})
    assert r.status_code == 200 and UID in db.baglanti and BASKA not in db.baglanti


def test_callback_gecersiz_state_ve_iptal():
    s, db, _ = servis()
    c = kur_google(s, db)
    assert c.get("/google/callback", params={"code": "k", "state": "bozuk.imza"}).status_code == 400
    assert c.get("/google/callback", params={"error": "access_denied", "state": "x"}).status_code == 400
    assert c.get("/google/callback").status_code == 400
    assert db.baglanti == {}


def test_durum_baglan_ayril_ve_yapilandirilmamis():
    s, db, sahte = servis()
    c = kur_google(s, db)
    assert c.get("/google/durum").json() == {"yapilandirildi": True, "bagli": False}
    assert c.get("/google/baglan").json()["url"].startswith("https://accounts.google.com/")
    baglan(s, db)
    assert c.get("/google/durum").json()["bagli"] is True
    assert c.post("/google/ayril").status_code == 204 and db.baglanti == {}
    assert any(str(i.url).startswith(google.IPTAL_ADRESI) for i in sahte.istekler)     # Google'da da iptal
    bos = kur_google(None, db)
    assert bos.get("/google/durum").json() == {"yapilandirildi": False, "bagli": False}
    assert bos.get("/google/baglan").status_code == 503


# ---------------------------------------------------------------- gönderme
def test_mail_gonderilir():
    s, db, sahte = servis()
    baglan(s, db)
    asyncio.run(s.gonder(UID, "mail", {"alici": ["hoca@ankara.edu.tr"], "konu": "Randevu ğüş", "govde": "Merhaba hocam"}))
    istek = sahte.istekler[-1]
    assert str(istek.url) == google.GMAIL_GONDER and istek.headers["authorization"] == "Bearer erisim-1"
    ham = base64.urlsafe_b64decode(json.loads(istek.content)["raw"] + "==").decode()
    assert "hoca@ankara.edu.tr" in ham and "Merhaba hocam" in ham and "Subject:" in ham


def test_takvim_etkinligi_eklenir():
    s, db, sahte = servis()
    baglan(s, db)
    b, e = yarin()
    asyncio.run(s.gonder(UID, "takvim", {"baslik": "Toplantı", "baslangic": b, "bitis": e, "yer": "B-204", "aciklama": None}))
    istek, govde = sahte.istekler[-1], json.loads(sahte.istekler[-1].content)
    assert str(istek.url) == google.TAKVIM_EKLE
    assert govde["summary"] == "Toplantı" and govde["location"] == "B-204" and "description" not in govde
    assert govde["start"] == {"dateTime": b, "timeZone": "Europe/Istanbul"}


def test_bagli_degilse_baglanti_yok():
    s, _, sahte = servis()
    with pytest.raises(BaglantiYok):
        asyncio.run(s.gonder(UID, "mail", {"alici": ["a@ankara.edu.tr"], "konu": "k", "govde": "g"}))
    assert sahte.istekler == []


def test_erisim_geri_cekildiyse_kayit_silinir_ve_baglanti_yok():
    s, db, _ = servis(Sahte(token=(400, {"error": "invalid_grant"})))
    baglan(s, db)
    with pytest.raises(BaglantiYok):
        asyncio.run(s.gonder(UID, "mail", {"alici": ["a@ankara.edu.tr"], "konu": "k", "govde": "g"}))
    assert db.baglanti == {}


def test_401_baglanti_yok_500_gondermehatasi_ve_icerik_loglanmaz(caplog):
    caplog.set_level(logging.DEBUG)
    icerik = {"alici": ["a@ankara.edu.tr"], "konu": "COK-OZEL-KONU", "govde": "COK-OZEL-GOVDE"}
    s, db, _ = servis(Sahte(gonder=(401, {})))
    baglan(s, db)
    with pytest.raises(BaglantiYok):
        asyncio.run(s.gonder(UID, "mail", icerik))
    s, db, _ = servis(Sahte(gonder=(500, {"error": "COK-OZEL-GOVDE"})))
    baglan(s, db)
    with pytest.raises(GondermeHatasi):
        asyncio.run(s.gonder(UID, "mail", icerik))
    assert "COK-OZEL" not in caplog.text and "yenile-1" not in caplog.text and "erisim-1" not in caplog.text


def test_baska_kullanicinin_baglantisi_kullanilmaz():
    s, db, sahte = servis()
    baglan(s, db, uid=BASKA)
    with pytest.raises(BaglantiYok):
        asyncio.run(s.gonder(UID, "mail", {"alici": ["a@ankara.edu.tr"], "konu": "k", "govde": "g"}))


# ---------------------------------------------------------------- uçtan uca: taslak → onay → Gmail
def test_taslak_onayla_google_ile_gonderir_ve_baglanti_yoksa_412():
    s, _, sahte = servis()
    db = BaglantiDb()
    s.db = db
    app = FastAPI()
    app.include_router(taslak_router(lambda: db, get_current_user, lambda: s))
    app.dependency_overrides[get_current_user] = lambda: {"id": UID, "email": None}
    c = TestClient(app)
    tid = c.post("/me/taslaklar/mail", json=MAIL).json()["id"]
    assert c.post(f"/me/taslaklar/{tid}/onayla").status_code == 412 and db.satirlar[tid]["durum"] == "taslak"
    baglan(s, db)
    r = c.post(f"/me/taslaklar/{tid}/onayla")
    assert r.status_code == 200 and r.json()["durum"] == "gonderildi"
    assert str(sahte.istekler[-1].url) == google.GMAIL_GONDER


def test_db_baglanti_sorgulari_kullaniciya_baglanir():
    istekler = []

    def handler(req):
        istekler.append(req)
        return httpx.Response(200, json=[{"refresh_token_sifreli": "x", "kapsamlar": "k"}])

    from app.db import Db
    db = Db("http://sb.test", "k", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    asyncio.run(db.google_baglanti_getir(UID))
    assert dict(istekler[-1].url.params)["user_id"] == f"eq.{UID}"
    asyncio.run(db.google_baglanti_sil(UID))
    assert istekler[-1].method == "DELETE" and dict(istekler[-1].url.params) == {"user_id": f"eq.{UID}"}
    asyncio.run(db.google_baglanti_kaydet(UID, "sifreli", "k"))
    assert istekler[-1].method == "POST" and json.loads(istekler[-1].content)["user_id"] == UID


def test_callback_veritabani_hatasinda_sayfa_doner_ve_sir_loglanmaz(caplog):
    s, db, _ = servis()

    async def patla(*a, **k):
        raise httpx.HTTPStatusError("x", request=httpx.Request("POST", "http://sb"),
                                    response=httpx.Response(404, text='{"code":"PGRST205","message":"tablo yok"}'))
    db.google_baglanti_kaydet = patla
    c = kur_google(s, db)
    r = c.get("/google/callback", params={"code": "gizli-kod", "state": s.sifre.state_uret(UID)})
    assert r.status_code == 500 and "Internal Server Error" not in r.text
    assert "PGRST205" in caplog.text and "gizli-kod" not in caplog.text and "yenile-1" not in caplog.text
