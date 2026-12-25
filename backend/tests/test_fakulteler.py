import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import fakulteler
from app.auth import get_current_user
from app.db import Db

UID = "11111111-1111-1111-1111-111111111111"


class SahteDb:
    def __init__(self):
        self.takip = {}

    async def fakulteler_of(self, user_id):
        return list(self.takip.get(user_id, []))

    async def fakulteleri_ayarla(self, user_id, kodlar):
        self.takip[user_id] = list(kodlar)


def kur(kullanici=UID):
    db = SahteDb()
    app = FastAPI()
    app.include_router(fakulteler.router_olustur(lambda: db, get_current_user))
    app.dependency_overrides[get_current_user] = lambda: {"id": kullanici, "email": None}
    return TestClient(app), db


def test_liste_giris_istemez_ve_veri_dosyasi_tutarli():
    c, _ = kur()
    j = c.get("/fakulteler").json()
    kodlar = [f["kod"] for f in j]
    assert len(kodlar) == len(set(kodlar)) >= 10 and all(f["takip"] is False for f in j)
    assert all(f["url"] is None or f["url"].startswith("https://") for f in j)
    muh = next(f for f in j if f["kod"] == "muhendislik")
    assert any(b["ad"] == "Bilgisayar Mühendisliği" for b in muh["bolumler"])


def test_takip_ayarla_okunur_ve_sadece_kendi_kullanicisina_yazar():
    c, db = kur()
    r = c.put("/me/fakulteler", json={"fakulteler": ["muhendislik", "fen", "fen"]})
    assert r.status_code == 200 and {f["kod"] for f in r.json() if f["takip"]} == {"muhendislik", "fen"}
    assert db.takip == {UID: ["muhendislik", "fen"]}                     # yinelenen atıldı
    assert {f["kod"] for f in c.get("/me/fakulteler").json() if f["takip"]} == {"muhendislik", "fen"}
    assert c.put("/me/fakulteler", json={"fakulteler": []}).status_code == 200 and db.takip[UID] == []


@pytest.mark.parametrize("govde", [{"fakulteler": ["yok-boyle-fakulte"]}, {"fakulteler": ["fen"] * 6 + ["hukuk"]},
                                    {"fakulteler": ["muhendislik", "fen", "hukuk", "tip", "ziraat", "veteriner"]}, {}])
def test_gecersiz_kod_ve_sinir_reddedilir(govde):
    c, db = kur()
    assert c.put("/me/fakulteler", json=govde).status_code == 422 and db.takip == {}


def test_db_sorgulari_kullaniciya_baglanir():
    istekler = []

    def handler(req):
        istekler.append(req)
        return httpx.Response(200, json=[{"fakulte_kodu": "fen"}])

    import asyncio
    db = Db("http://sb.test", "k", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert asyncio.run(db.fakulteler_of(UID)) == ["fen"] and dict(istekler[-1].url.params)["user_id"] == f"eq.{UID}"
    asyncio.run(db.fakulteleri_ayarla(UID, ["fen", "hukuk"]))
    assert istekler[-2].method == "DELETE" and dict(istekler[-2].url.params) == {"user_id": f"eq.{UID}"}
    assert istekler[-1].method == "POST" and len(__import__("json").loads(istekler[-1].content)) == 2
