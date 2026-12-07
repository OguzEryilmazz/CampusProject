"""GET /duyurular: documents tablosundaki duyuruları, kullanıcının rol/fakültesine göre listeler."""
import httpx
import pytest
from fastapi.testclient import TestClient

from app import auth, main
from app.db import Db


def test_erisim_filtresi_rol_ve_fakulte():
    assert Db.erisim_filtresi("ogrenci", "Mühendislik Fakültesi") == (
        '(or(roller.eq.{},roller.cs.{"ogrenci"}),or(fakulte.is.null,fakulte.eq."Mühendislik Fakültesi"))')
    assert Db.erisim_filtresi(None, None) == "(or(roller.eq.{}),or(fakulte.is.null))"   # profilsiz: yalnızca herkese açık
    assert '\\"' in Db._tirnak('a"b')                                                    # tırnak kaçırılır (filtre enjeksiyonu yok)


async def test_db_sorgulari_dogru_gider():
    istekler = []

    def handler(req):
        istekler.append(req)
        if req.url.path.endswith("/documents"):
            return httpx.Response(200, json=[{"id": 7, "baslik": "B", "kaynak_url": "u", "yayin_tarihi": "2026-12-01"}])
        return httpx.Response(200, json=[{"document_id": 7, "icerik": "B\nmetin"}])

    db = Db("https://x.supabase.co", "k", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    belgeler = await db.list_documents("duyuru", "ogrenci", "Hukuk", 20, 40)
    ilk = await db.first_chunks([7])
    assert ilk == {7: "B\nmetin"} and await db.first_chunks([]) == {}
    p = istekler[0].url.params
    assert p["tur"] == "eq.duyuru" and p["limit"] == "20" and p["offset"] == "40"
    assert p["order"] == "yayin_tarihi.desc.nullslast,updated_at.desc"
    assert 'roller.cs.{"ogrenci"}' in p["and"]
    assert istekler[1].url.params["document_id"] == "in.(7)" and istekler[1].url.params["chunk_index"] == "eq.0"


def test_ozet_uret():
    metin = "Mazeret Sınavı\nYayın tarihi: 2026-12-01\n" + ("Uzun bir açıklama cümlesi. " * 20)
    o = main.ozet_uret(metin, "Mazeret Sınavı")
    assert "Yayın tarihi" not in o and not o.startswith("Mazeret Sınavı") and o.endswith("…") and len(o) <= 201
    assert main.ozet_uret("", "X") == "" and main.ozet_uret("X\nkısa", "X") == "kısa"


class FakeDb:
    def __init__(self):
        self.cagri = []

    async def user_scope(self, uid):
        return ("ogrenci", "Mühendislik Fakültesi")

    async def list_documents(self, tur, rol, fakulte, limit, offset):
        self.cagri.append((tur, rol, fakulte, limit, offset))
        return [{"id": 1, "baslik": "Mazeret", "kaynak_url": "https://x/y", "yayin_tarihi": "2026-12-01"},
                {"id": 2, "baslik": "Tarihsiz", "kaynak_url": None, "yayin_tarihi": None}]

    async def first_chunks(self, ids):
        return {1: "Mazeret\nYayın tarihi: 2026-12-01\nMazeret sınavları 12 Ocak'ta."}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setenv("SUPABASE_URL", "https://x.supabase.co")
    monkeypatch.setenv("SUPABASE_ANON_KEY", "k")
    auth._CACHE.clear()

    def handler(req):
        if req.headers.get("authorization") == "Bearer gecerli":
            return httpx.Response(200, json={"id": "u1", "email": "a@b.c"})
        return httpx.Response(401, json={})

    monkeypatch.setattr(auth, "_http", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    db = FakeDb()
    monkeypatch.setitem(main.state, "db", db)
    c = TestClient(main.app)
    c.db = db
    return c


H = {"Authorization": "Bearer gecerli"}


def test_girissiz_401(client):
    assert client.get("/duyurular").status_code == 401


def test_liste_ve_alanlar(client):
    r = client.get("/duyurular", headers=H)
    assert r.status_code == 200
    assert r.json() == [
        {"id": 1, "baslik": "Mazeret", "tarih": "2026-12-01", "ozet": "Mazeret sınavları 12 Ocak'ta.", "kaynak_url": "https://x/y"},
        {"id": 2, "baslik": "Tarihsiz", "tarih": None, "ozet": "", "kaynak_url": None}]


def test_rol_ve_fakulte_profilden_gelir_istemciden_degil(client):
    client.get("/duyurular", params={"rol": "idari", "fakulte": "Hukuk", "limit": 5, "offset": 10}, headers=H)
    assert client.db.cagri == [("duyuru", "ogrenci", "Mühendislik Fakültesi", 5, 10)]


def test_dogrulama_ve_hata(client, monkeypatch):
    assert client.get("/duyurular", params={"limit": 100}, headers=H).status_code == 422
    assert client.get("/duyurular", params={"offset": -1}, headers=H).status_code == 422

    async def patla(*a):
        raise RuntimeError("gizli ayrıntı")
    monkeypatch.setattr(client.db, "list_documents", patla)
    r = client.get("/duyurular", headers=H)
    assert r.status_code == 503 and "gizli" not in r.text
